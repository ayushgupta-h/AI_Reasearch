"""Unit tests for RedisCacheService, fail-open fallback, wiring, and HealthService probe."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import get_settings
from app.infrastructure.local_cache import LocalCacheService
from app.infrastructure.redis_cache import (
    RedisCacheService,
    build_cache_service,
    build_redis_client_kwargs,
    normalize_redis_url,
    reset_shared_cache,
)
from app.schemas.enums import HealthState
from app.services.container import ServiceContainer
from app.services.health_service import HealthService


class _FakeRedisClient:
    def __init__(self, *, fail: bool = False, ping_ok: bool = True) -> None:
        self.fail = fail
        self.ping_ok = ping_ok
        self.store: dict[str, str] = {}
        self.last_px: int | None = None
        self.closed = False

    def ping(self) -> bool:
        if self.fail:
            raise ConnectionError("redis connection lost")
        return self.ping_ok

    def get(self, key: str) -> str | None:
        if self.fail:
            raise ConnectionError("redis read failed")
        return self.store.get(key)

    def set(self, key: str, value: str, px: int | None = None) -> bool:
        if self.fail:
            raise ConnectionError("redis write failed")
        self.store[key] = value
        self.last_px = px
        return True

    def delete(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis delete failed")
        return 1 if self.store.pop(key, None) is not None else 0

    def exists(self, key: str) -> int:
        if self.fail:
            raise ConnectionError("redis exists failed")
        return 1 if key in self.store else 0

    def close(self) -> None:
        self.closed = True


class _FakeDB:
    def healthcheck(self) -> bool:
        return True


class _FakeStorage:
    def exists(self, key: str) -> bool:
        return True


class _FakeJobs:
    pass


class TestRedisCacheService:
    def test_get_set_delete_exists_and_json(self) -> None:
        client = _FakeRedisClient()
        cache = RedisCacheService(client, prefix="quest:")

        cache.set("k1", "v1", ttl_seconds=12.5)
        assert client.store["quest:k1"] == "v1"
        assert client.last_px == 12500
        assert cache.get("k1") == "v1"
        assert cache.exists("k1") is True

        cache.set_json("obj", {"a": 1, "b": ["x"]}, ttl_seconds=60)
        assert cache.get_json("obj") == {"a": 1, "b": ["x"]}

        assert cache.delete("k1") is True
        assert cache.exists("k1") is False
        assert cache.delete("missing") is False

    def test_validation_matches_local_cache_contract(self) -> None:
        cache = RedisCacheService(_FakeRedisClient())
        with pytest.raises(ValueError):
            cache.get("")
        with pytest.raises(TypeError):
            cache.set("k", 123)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            cache.set("k", "v", ttl_seconds=0)

    def test_fail_open_falls_back_to_local_cache_on_redis_error(self) -> None:
        client = _FakeRedisClient(fail=True)
        cache = RedisCacheService(client, cooldown_seconds=10.0)

        cache.set("k1", "fallback-value", ttl_seconds=30)
        assert cache.backend_name == "redis_fallback_local"
        assert cache.get("k1") == "fallback-value"
        assert cache.exists("k1") is True
        assert cache.delete("k1") is True
        assert cache.get("k1") is None
        assert cache.ping() is False

        # Recovers once ping succeeds again
        client.fail = False
        assert cache.ping() is True
        assert cache.backend_name == "redis"


class TestRedisWiringAndHealth:
    def test_build_cache_service_routes_by_env_and_redis_url(self) -> None:
        base = get_settings()
        test_cfg = dataclasses.replace(base, app_env="test", redis_url="rediss://example:6379/0")
        assert isinstance(build_cache_service(test_cfg), LocalCacheService)

        prod_no_redis = dataclasses.replace(base, app_env="production", redis_url="")
        assert isinstance(build_cache_service(prod_no_redis), LocalCacheService)

        prod_with_redis = dataclasses.replace(base, app_env="production", redis_url="rediss://example:6379/0")
        fake_svc = RedisCacheService(_FakeRedisClient())
        with patch.object(RedisCacheService, "from_url", return_value=fake_svc) as m_from_url:
            built = build_cache_service(prod_with_redis)
        m_from_url.assert_called_once_with("rediss://example:6379/0")
        assert built is fake_svc

    def test_health_service_uses_real_ping_when_available(self) -> None:
        base = dataclasses.replace(
            get_settings(),
            app_env="production",
            redis_url="rediss://example:6379/0",
            sessions_db_path=Path(":memory:"),
        )
        client = _FakeRedisClient(fail=False)
        redis_cache = RedisCacheService(client)
        hs = HealthService(
            base,
            database=_FakeDB(),
            cache=redis_cache,
            jobs=_FakeJobs(),
            storage=_FakeStorage(),
        )
        dep_ok = hs.dependencies()
        redis_check_ok = next(c for c in dep_ok.checks if c.name == "redis")
        assert redis_check_ok.state == HealthState.OK

        # Simulate Redis disconnect -> must report ERROR with redacted cause
        client.fail = True
        dep_err = hs.dependencies()
        redis_check_err = next(c for c in dep_err.checks if c.name == "redis")
        assert redis_check_err.state == HealthState.ERROR
        assert "ConnectionError" in redis_check_err.detail

    def test_normalize_redis_url_and_tls_kwargs(self) -> None:
        assert normalize_redis_url('  "(rediss://default:pw@my-db.upstash.io:6379)"  ') == "rediss://default:pw@my-db.upstash.io:6379"
        assert normalize_redis_url('"redis://default:pw@my-db.upstash.io:6379"') == "rediss://default:pw@my-db.upstash.io:6379"
        assert normalize_redis_url("(rediss://default:pw@my-db.upstash.io:6379)") == "rediss://default:pw@my-db.upstash.io:6379"
        kw = build_redis_client_kwargs("rediss://default:pw@my-db.upstash.io:6379")
        assert kw["retry_on_timeout"] is True
        assert kw["health_check_interval"] == 30
        assert "ssl_ca_certs" in kw

    def test_service_container_closes_cache_on_shutdown(self, tmp_path: Path) -> None:
        settings = dataclasses.replace(
            get_settings(),
            app_env="test",
            database_url="",
            reports_dir=tmp_path / "reports",
            exports_dir=tmp_path / "reports" / "exports",
            sessions_db_path=tmp_path / "sessions.db",
            chroma_dir=tmp_path / "chroma",
            log_file=None,
        )
        settings.ensure_directories()
        client = _FakeRedisClient()
        container = ServiceContainer(settings, cache=RedisCacheService(client))
        container.shutdown()
        assert client.closed is True
        reset_shared_cache()

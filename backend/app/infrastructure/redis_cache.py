"""
app/infrastructure/redis_cache.py
=================================
Redis-backed implementation of :class:`app.infrastructure.ports.CacheService`
with transparent fail-open fallback to :class:`LocalCacheService`.

Works seamlessly with both standard ``redis://`` and TLS-encrypted ``rediss://``
(e.g. Upstash / Render Key Value) endpoints.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Optional

from app.config import Settings, get_settings
from app.infrastructure.local_cache import LocalCacheService
from app.infrastructure.ports import CacheService
from app.observability import get_logger, redact

logger = get_logger("app.infrastructure.redis_cache")


class RedisCacheService:
    """Thread-safe Redis cache with fail-open fallback to an in-memory cache."""

    def __init__(
        self,
        client: Any,
        *,
        prefix: str = "quest:",
        cooldown_seconds: float = 30.0,
        fallback: Optional[LocalCacheService] = None,
    ) -> None:
        self._client = client
        self._prefix = prefix if prefix.endswith(":") or not prefix else f"{prefix}:"
        self._cooldown_seconds = max(1.0, float(cooldown_seconds))
        self._fallback = fallback or LocalCacheService()
        self._lock = threading.Lock()
        self._cooldown_until: float = 0.0
        self._last_warn_at: float = 0.0

    @classmethod
    def from_url(
        cls,
        url: str,
        *,
        prefix: str = "quest:",
        socket_timeout: float = 2.5,
        cooldown_seconds: float = 30.0,
        fallback: Optional[LocalCacheService] = None,
    ) -> "RedisCacheService":
        import redis

        client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=socket_timeout,
            socket_timeout=socket_timeout,
            retry_on_timeout=True,
            health_check_interval=30,
        )
        return cls(
            client,
            prefix=prefix,
            cooldown_seconds=cooldown_seconds,
            fallback=fallback,
        )

    # ── Status & lifecycle ────────────────────────────────────────────────

    @property
    def backend_name(self) -> str:
        if time.monotonic() < self._cooldown_until:
            return "redis_fallback_local"
        return "redis"

    def ping(self) -> bool:
        """Probe Redis connectivity directly without falling back."""
        try:
            ok = bool(self._client.ping())
            if ok:
                with self._lock:
                    self._cooldown_until = 0.0
            return ok
        except Exception as exc:
            self._trip_cooldown(exc, op="ping")
            return False

    def close(self) -> None:
        """Release underlying connection pool sockets cleanly."""
        try:
            if hasattr(self._client, "close"):
                self._client.close()
            pool = getattr(self._client, "connection_pool", None)
            if pool is not None and hasattr(pool, "disconnect"):
                pool.disconnect()
        except Exception:
            pass

    # ── CacheService protocol ─────────────────────────────────────────────

    def get(self, key: str) -> Optional[str]:
        self._validate_key(key)
        if self._in_cooldown():
            return self._fallback.get(key)
        try:
            val = self._client.get(self._full_key(key))
            if val is None:
                return None
            return str(val)
        except Exception as exc:
            self._trip_cooldown(exc, op="get")
            return self._fallback.get(key)

    def set(self, key: str, value: str, ttl_seconds: Optional[float] = None) -> None:
        self._validate_key(key)
        if not isinstance(value, str):
            raise TypeError("Cache values must be strings")
        if ttl_seconds is not None and ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive when provided")

        if self._in_cooldown():
            self._fallback.set(key, value, ttl_seconds=ttl_seconds)
            return

        full_key = self._full_key(key)
        try:
            if ttl_seconds is None:
                self._client.set(full_key, value)
            else:
                ttl_ms = max(1, int(round(float(ttl_seconds) * 1000)))
                self._client.set(full_key, value, px=ttl_ms)
        except Exception as exc:
            self._trip_cooldown(exc, op="set")
            self._fallback.set(key, value, ttl_seconds=ttl_seconds)

    def delete(self, key: str) -> bool:
        self._validate_key(key)
        if self._in_cooldown():
            return self._fallback.delete(key)
        try:
            deleted = self._client.delete(self._full_key(key))
            self._fallback.delete(key)
            return bool(deleted)
        except Exception as exc:
            self._trip_cooldown(exc, op="delete")
            return self._fallback.delete(key)

    def exists(self, key: str) -> bool:
        self._validate_key(key)
        if self._in_cooldown():
            return self._fallback.exists(key)
        try:
            return bool(self._client.exists(self._full_key(key)))
        except Exception as exc:
            self._trip_cooldown(exc, op="exists")
            return self._fallback.exists(key)

    # ── JSON helpers ──────────────────────────────────────────────────────

    def get_json(self, key: str) -> Optional[Any]:
        raw = self.get(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    def set_json(
        self, key: str, value: Any, ttl_seconds: Optional[float] = None
    ) -> None:
        self.set(key, json.dumps(value, ensure_ascii=False), ttl_seconds=ttl_seconds)

    # ── Internals ─────────────────────────────────────────────────────────

    def _full_key(self, key: str) -> str:
        return f"{self._prefix}{key}"

    @staticmethod
    def _validate_key(key: str) -> None:
        if not isinstance(key, str) or not key:
            raise ValueError("Cache keys must be non-empty strings")

    def _in_cooldown(self) -> bool:
        return time.monotonic() < self._cooldown_until

    def _trip_cooldown(self, exc: Exception, *, op: str) -> None:
        now = time.monotonic()
        should_log = False
        with self._lock:
            self._cooldown_until = now + self._cooldown_seconds
            if now - self._last_warn_at >= self._cooldown_seconds:
                self._last_warn_at = now
                should_log = True
        if should_log:
            logger.warning(
                "redis.cache_fallback_local",
                extra={"operation": op, "error": redact(str(exc))},
            )


def build_cache_service(settings: Optional[Settings] = None) -> CacheService:
    """Return :class:`RedisCacheService` when ``REDIS_URL`` is set, else :class:`LocalCacheService`."""
    cfg = settings or get_settings()
    url = (cfg.redis_url or "").strip()
    env = (cfg.app_env or "").strip().lower()
    if url and env != "test":
        try:
            return RedisCacheService.from_url(url)
        except Exception as exc:
            logger.warning(
                "redis.init_failed_using_local_cache",
                extra={"error": redact(str(exc))},
            )
    return LocalCacheService()


_SHARED_CACHE_LOCK = threading.Lock()
_SHARED_CACHE: Optional[CacheService] = None


def get_shared_cache(settings: Optional[Settings] = None) -> CacheService:
    """Return a process-wide pooled cache adapter shared across pipeline helpers."""
    global _SHARED_CACHE
    with _SHARED_CACHE_LOCK:
        if _SHARED_CACHE is None:
            _SHARED_CACHE = build_cache_service(settings)
        return _SHARED_CACHE


def reset_shared_cache() -> None:
    """Close and clear the shared cache singleton (for tests)."""
    global _SHARED_CACHE
    with _SHARED_CACHE_LOCK:
        if _SHARED_CACHE is not None and hasattr(_SHARED_CACHE, "close"):
            try:
                _SHARED_CACHE.close()  # type: ignore[attr-defined]
            except Exception:
                pass
        _SHARED_CACHE = None


__all__ = [
    "RedisCacheService",
    "build_cache_service",
    "get_shared_cache",
    "reset_shared_cache",
]

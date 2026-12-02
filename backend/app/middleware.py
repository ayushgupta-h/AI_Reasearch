"""
app/middleware.py
=================
Pure-ASGI request context middleware.

Implemented as raw ASGI (not ``BaseHTTPMiddleware``) so Server-Sent Event
responses keep streaming chunk-by-chunk instead of being buffered by an
intermediate task group.

Responsibilities
----------------
* Assign a request ID, expose it as ``request.state.request_id`` and the
  ``X-Request-ID`` response header, and bind it to the logging context.
* Log one ``request.completed`` record with method, path, status and duration.
* Never log query strings (they can carry ``?token=<JWT>``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from collections import deque
from typing import Any, Awaitable, Callable, Deque, Dict, MutableMapping, Optional, Tuple

from app.observability import (
    current_request_id,
    get_logger,
    log_context,
    new_request_id,
    reset_user_context,
)

logger = get_logger("app.request")

ASGIApp = Callable[
    [MutableMapping[str, Any], Callable[[], Awaitable[dict]], Callable[[dict], Awaitable[None]]],
    Awaitable[None],
]


class RequestContextMiddleware:
    """Bind a request ID and emit a completion log for each HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        request_id = new_request_id()
        scope.setdefault("state", {})["request_id"] = request_id
        # Never inherit a previous request's user binding.
        reset_user_context()
        method = scope.get("method", "GET")
        path = scope.get("path", "/")
        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: dict) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        with log_context(request_id=request_id):
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception:
                logger.exception(
                    "request.failed",
                    extra={
                        "path": path,
                        "status_code": 500,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    },
                )
                raise
            finally:
                duration_ms = round((time.perf_counter() - started) * 1000, 1)
                logger.info(
                    "request.completed",
                    extra={
                        "path": path,
                        "status_code": status_code,
                        "duration_ms": duration_ms,
                        "method": method,
                    },
                )
                reset_user_context()


class RateLimitMiddleware:
    """Pure-ASGI sliding-window rate limiter with optional Redis backing."""

    _EXEMPT_PREFIXES = ("/health", "/auth/config", "/openapi.json", "/docs", "/redoc")
    _REDIS_OP_TIMEOUT_SECONDS = 0.25
    _REDIS_CIRCUIT_COOLDOWN_SECONDS = 60.0

    def __init__(
        self,
        app: ASGIApp,
        *,
        enabled: bool = True,
        general_limit: int = 300,
        expensive_limit: int = 20,
        window_seconds: int = 60,
        redis_url: str = "",
    ) -> None:
        self.app = app
        self.enabled = enabled
        self.general_limit = max(1, int(general_limit))
        self.expensive_limit = max(1, int(expensive_limit))
        self.window_seconds = max(1, int(window_seconds))
        self.redis_url = redis_url
        self._lock = threading.Lock()
        self._windows: Dict[str, Deque[float]] = {}
        self._redis: Any = None
        self._redis_loop_id: Optional[int] = None
        self._redis_retry_at: float = 0.0
        if enabled and redis_url:
            try:
                import redis.asyncio as aioredis  # type: ignore  # noqa: F401

                self._aioredis_mod: Any = aioredis
            except Exception:
                self._aioredis_mod = None
        else:
            self._aioredis_mod = None

    @staticmethod
    def _is_expensive(method: str, path: str) -> bool:
        if method != "POST":
            return False
        if path in {"/research", "/chat", "/documents/upload", "/documents", "/documents/chat/multi", "/report-comparisons"}:
            return True
        return path.startswith("/documents/") and path.endswith("/chat")

    @staticmethod
    def _client_key(scope: MutableMapping[str, Any]) -> str:
        raw_headers = dict(scope.get("headers") or [])
        auth = raw_headers.get(b"authorization", b"").decode("latin-1").strip()
        if auth:
            digest = hashlib.sha256(auth.encode("utf-8")).hexdigest()[:16]
            return f"tok:{digest}"
        forwarded = raw_headers.get(b"x-forwarded-for", b"").decode("latin-1").split(",")[0].strip()
        if forwarded:
            return f"ip:{forwarded}"
        client = scope.get("client")
        host = client[0] if client else "unknown"
        return f"ip:{host}"

    def _consume_local(self, bucket_key: str, limit: int) -> Tuple[bool, int, int]:
        now = time.time()
        window_start = now - self.window_seconds

        with self._lock:
            dq = self._windows.setdefault(bucket_key, deque())
            while dq and dq[0] <= window_start:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(self.window_seconds - (now - dq[0])) + 1)
                return False, 0, retry_after
            dq.append(now)
            remaining = max(0, limit - len(dq))
            reset_in = max(1, int(self.window_seconds - (now - dq[0])) + 1)
            return True, remaining, reset_in

    def _get_async_redis(self) -> Any:
        if self._aioredis_mod is None or not self.redis_url:
            return None
        if time.monotonic() < self._redis_retry_at:
            return None
        try:
            loop_id = id(asyncio.get_running_loop())
        except RuntimeError:
            return None
        if self._redis is None or self._redis_loop_id != loop_id:
            self._redis = self._aioredis_mod.Redis.from_url(
                self.redis_url,
                socket_timeout=self._REDIS_OP_TIMEOUT_SECONDS,
                socket_connect_timeout=self._REDIS_OP_TIMEOUT_SECONDS,
            )
            self._redis_loop_id = loop_id
        return self._redis

    async def _consume(self, bucket_key: str, limit: int) -> Tuple[bool, int, int]:
        client = self._get_async_redis()
        if client is not None:
            now = time.time()
            window_start = now - self.window_seconds
            try:
                member = f"{now}:{time.perf_counter_ns()}"
                pipe = client.pipeline()
                pipe.zremrangebyscore(bucket_key, 0, window_start)
                pipe.zcard(bucket_key)
                pipe.zadd(bucket_key, {member: now})
                pipe.expire(bucket_key, self.window_seconds + 5)
                _, current_count, _, _ = await asyncio.wait_for(
                    pipe.execute(), timeout=self._REDIS_OP_TIMEOUT_SECONDS
                )
                used = int(current_count)
                if used >= limit:
                    await asyncio.wait_for(
                        client.zrem(bucket_key, member),
                        timeout=self._REDIS_OP_TIMEOUT_SECONDS,
                    )
                    return False, 0, self.window_seconds
                return True, max(0, limit - used - 1), self.window_seconds
            except Exception:
                # Back off briefly when Redis is unreachable or high-latency so
                # API endpoints fail open to the low-latency in-memory limiter.
                self._redis_retry_at = time.monotonic() + self._REDIS_CIRCUIT_COOLDOWN_SECONDS

        return self._consume_local(bucket_key, limit)

    async def __call__(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        if not self.enabled or scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", "/"))
        if method == "OPTIONS" or any(path.startswith(p) for p in self._EXEMPT_PREFIXES):
            await self.app(scope, receive, send)
            return

        expensive = self._is_expensive(method, path)
        limit = self.expensive_limit if expensive else self.general_limit
        tier = "ai" if expensive else "api"
        key = f"rl:{tier}:{self._client_key(scope)}"

        allowed, remaining, retry_after = await self._consume(key, limit)
        rate_headers = [
            (b"x-ratelimit-limit", str(limit).encode("latin-1")),
            (b"x-ratelimit-remaining", str(remaining).encode("latin-1")),
            (b"x-ratelimit-reset", str(retry_after).encode("latin-1")),
        ]

        if not allowed:
            req_id = scope.get("state", {}).get("request_id") or current_request_id() or ""
            payload = json.dumps(
                {
                    "detail": "Rate limit exceeded. Please wait before retrying.",
                    "error_code": "rate_limited",
                    "request_id": req_id,
                }
            ).encode("utf-8")
            headers = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode("latin-1")),
                (b"retry-after", str(retry_after).encode("latin-1")),
                *rate_headers,
            ]
            await send({"type": "http.response.start", "status": 429, "headers": headers})
            await send({"type": "http.response.body", "body": payload})
            return

        async def send_wrapper(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.extend(rate_headers)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)

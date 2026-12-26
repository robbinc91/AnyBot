"""Redis-backed sliding-window rate limiter with trusted-proxy IP handling and fallback."""

import asyncio
import ipaddress
import logging
import math
import time
import uuid
from collections import defaultdict, deque

import redis.asyncio as aioredis
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings, get_settings
from app.core.errors import AppError

logger = logging.getLogger(__name__)

_redis_client: aioredis.Redis | None = None
_redis_url: str | None = None

# In-process fallback limiter state used only when Redis is unavailable.
_fallback_lock = asyncio.Lock()
_fallback_buckets: dict[str, deque[float]] = defaultdict(deque)


def set_redis_client(client: aioredis.Redis | None) -> None:
    """Override the Redis client (primarily for testing)."""
    global _redis_client, _redis_url
    _redis_client = client
    _redis_url = None


async def get_redis_client(settings: Settings | None = None) -> aioredis.Redis:
    """Return a shared async Redis client for the configured REDIS_URL."""
    global _redis_client, _redis_url
    cfg = settings or get_settings()
    if _redis_client is not None and (_redis_url is None or _redis_url == cfg.redis_url):
        return _redis_client
    _redis_client = aioredis.from_url(
        cfg.redis_url,
        socket_connect_timeout=cfg.health_check_timeout_seconds,
        socket_timeout=cfg.health_check_timeout_seconds,
    )
    _redis_url = cfg.redis_url
    return _redis_client


async def close_redis_client() -> None:
    global _redis_client, _redis_url
    if _redis_client is not None:
        try:
            await _redis_client.aclose()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Ignoring error while closing Redis client: %s", type(exc).__name__)
    _redis_client = None
    _redis_url = None


def reset_fallback_limiter() -> None:
    """Clear in-process rate limiter buckets (for testing)."""
    _fallback_buckets.clear()


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw:
        return None
    try:
        return ipaddress.ip_address(raw.strip())
    except ValueError:
        return None


def _is_trusted_proxy(
    peer_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None,
    settings: Settings,
) -> bool:
    if peer_ip is None:
        return False
    return any(peer_ip in net for net in settings.trusted_proxy_networks)


def get_client_ip(request: Request, settings: Settings | None = None) -> str:
    """Resolve client IP, trusting X-Real-IP only from configured trusted proxy IPs."""
    cfg = settings or get_settings()
    peer_host = request.client.host if request.client else ""
    peer_ip = _parse_ip(peer_host)

    if _is_trusted_proxy(peer_ip, cfg):
        real_ip = _parse_ip(request.headers.get("X-Real-IP"))
        if real_ip is not None:
            return str(real_ip)

    if peer_ip is not None:
        return str(peer_ip)
    return peer_host or "unknown"


async def _check_redis_sliding_window(
    client: aioredis.Redis,
    key: str,
    limit: int,
    window_seconds: int,
) -> tuple[bool, int]:
    now = time.time()
    cutoff = now - window_seconds
    member = f"{now:.6f}:{uuid.uuid4().hex}"

    pipe = client.pipeline(transaction=True)
    pipe.zremrangebyscore(key, 0, cutoff)
    pipe.zcard(key)
    pipe.zadd(key, {member: now})
    pipe.expire(key, window_seconds + 1)
    results = await pipe.execute()

    current_count = int(results[1])
    if current_count >= limit:
        # Remove the entry we just added so blocked requests don't extend the lockout.
        await client.zrem(key, member)
        oldest = await client.zrange(key, 0, 0, withscores=True)
        if oldest:
            oldest_ts = float(oldest[0][1])
            retry_after = max(1, math.ceil((oldest_ts + window_seconds) - now))
        else:
            retry_after = window_seconds
        return False, retry_after

    return True, 0


async def _check_fallback_sliding_window(
    key: str,
    limit: int,
    window_seconds: int,
) -> tuple[bool, int]:
    now = time.monotonic()
    cutoff = now - window_seconds
    async with _fallback_lock:
        bucket = _fallback_buckets[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, math.ceil((bucket[0] + window_seconds) - now))
            return False, retry_after
        bucket.append(now)
        return True, 0


async def enforce_auth_rate_limit(
    request: Request,
    endpoint: str,
    settings: Settings | None = None,
) -> None:
    """Enforce per-IP sliding-window rate limiting on auth endpoints (default 10 req/min)."""
    cfg = settings or get_settings()
    client_ip = get_client_ip(request, cfg)
    key = f"rl:auth:{endpoint}:{client_ip}"
    limit = cfg.auth_rate_limit_attempts
    window = cfg.auth_rate_limit_window_seconds

    try:
        client = await get_redis_client(cfg)
        allowed, retry_after = await _check_redis_sliding_window(client, key, limit, window)
    except Exception as exc:  # noqa: BLE001 - fall back conservatively instead of failing open
        logger.warning(
            "Redis rate limiter unavailable (%s); using in-process fallback.", type(exc).__name__
        )
        allowed, retry_after = await _check_fallback_sliding_window(key, limit, window)

    if not allowed:
        raise AppError(
            status_code=429,
            detail="Too many requests. Please try again later.",
            code="rate_limited",
            headers={"Retry-After": str(retry_after)},
        )


_AUTH_RATE_LIMITED_PATHS: dict[str, str] = {
    "/api/v1/auth/setup": "setup",
    "/api/v1/auth/register": "register",
    "/api/v1/auth/login": "login",
}


class AuthRateLimitMiddleware:
    """Pure ASGI middleware that rate-limits auth POSTs before body/JSON/Pydantic parsing.

    Using pure ASGI avoids BaseHTTPMiddleware task-group overhead on SSE streaming routes.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method") == "POST":
            path = str(scope.get("path", "")).rstrip("/")
            endpoint = _AUTH_RATE_LIMITED_PATHS.get(path)
            if endpoint is not None:
                request = Request(scope, receive=receive)
                try:
                    await enforce_auth_rate_limit(request, endpoint, get_settings())
                except AppError as exc:
                    response = JSONResponse(
                        status_code=exc.status_code,
                        content={"detail": exc.detail, "code": exc.code},
                        headers=exc.headers,
                    )
                    await response(scope, receive, send)
                    return

        await self.app(scope, receive, send)

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException, Request, Response
from redis.asyncio import Redis
from redis.exceptions import NoScriptError


SLIDING_WINDOW_LUA = r"""
-- KEYS[1] = key
-- ARGV[1] = now_ms
-- ARGV[2] = window_ms
-- ARGV[3] = limit
-- ARGV[4] = member_suffix (random)

local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member_suffix = ARGV[4]

-- 1) prune old entries
redis.call("ZREMRANGEBYSCORE", key, 0, now_ms - window_ms)

-- 2) current count (after prune)
local count = redis.call("ZCARD", key)

local allowed = 0
if count < limit then
  allowed = 1
  redis.call("ZADD", key, now_ms, tostring(now_ms) .. ":" .. member_suffix)
  count = count + 1
end

-- 3) compute reset time based on oldest entry currently in the window
local oldest = redis.call("ZRANGE", key, 0, 0, "WITHSCORES")
local reset_ms = now_ms + window_ms
if oldest ~= false and #oldest >= 2 then
  reset_ms = tonumber(oldest[2]) + window_ms
end

-- 4) keep key alive just beyond the window
redis.call("PEXPIRE", key, window_ms + 1000)

local remaining = limit - count
if remaining < 0 then remaining = 0 end

return { allowed, remaining, reset_ms, count }
"""


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    reset_ms: int
    current: int

    @property
    def retry_after_seconds(self) -> int:
        now_ms = int(time.time() * 1000)
        delta_ms = self.reset_ms - now_ms
        if delta_ms <= 0:
            return 0
        return int((delta_ms + 999) / 1000)

    @property
    def reset_unix_seconds(self) -> int:
        return int((self.reset_ms + 999) / 1000)


class SlidingWindowRateLimiter:
    def __init__(self, redis: Redis, *, prefix: str = "rate") -> None:
        self._redis = redis
        self._prefix = prefix.rstrip(":")
        self._sha: str | None = None

    async def _ensure_script(self) -> str:
        if self._sha is None:
            self._sha = await self._redis.script_load(SLIDING_WINDOW_LUA)
        return self._sha

    async def hit(self, *, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        if limit <= 0:
            return RateLimitResult(allowed=False, remaining=0, reset_ms=int(time.time() * 1000), current=0)

        window_ms = int(window_seconds * 1000)
        now_ms = int(time.time() * 1000)
        member_suffix = secrets.token_hex(8)
        redis_key = f"{self._prefix}:{key}"

        sha = await self._ensure_script()
        try:
            allowed, remaining, reset_ms, current = await self._redis.evalsha(
                sha,
                1,
                redis_key,
                now_ms,
                window_ms,
                limit,
                member_suffix,
            )
        except NoScriptError:
            allowed, remaining, reset_ms, current = await self._redis.eval(
                SLIDING_WINDOW_LUA,
                1,
                redis_key,
                now_ms,
                window_ms,
                limit,
                member_suffix,
            )

        return RateLimitResult(
            allowed=bool(int(allowed)),
            remaining=int(remaining),
            reset_ms=int(reset_ms),
            current=int(current),
        )


IdentifierFn = Callable[[Request], str]


def default_identifier(request: Request) -> str:
    api_key = request.headers.get("x-api-key")
    if api_key:
        return f"key:{api_key}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


def rate_limit(
    *,
    limit: int,
    window_seconds: int,
    identifier: IdentifierFn = default_identifier,
) -> Callable[[Request, Response], None]:
    async def dependency(request: Request, response: Response) -> None:
        limiter: SlidingWindowRateLimiter | None = getattr(request.app.state, "rate_limiter", None)
        if limiter is None:
            raise RuntimeError("Rate limiter is not configured on app.state.rate_limiter")

        route = request.scope.get("route")
        route_path = getattr(route, "path", None) or request.url.path
        method = request.method.upper()
        ident = identifier(request)
        key = f"{ident}:{method}:{route_path}"
        result = await limiter.hit(key=key, limit=limit, window_seconds=window_seconds)

        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(result.remaining)
        response.headers["X-RateLimit-Reset"] = str(result.reset_unix_seconds)

        if not result.allowed:
            response.headers["Retry-After"] = str(result.retry_after_seconds)
            raise HTTPException(status_code=429, detail="Rate limit exceeded")

    return dependency

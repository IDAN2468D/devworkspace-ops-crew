import logging
import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter with optional Redis backend and automatic in-memory fallback."""

    def __init__(
        self,
        limit: int = 120,
        window_seconds: int = 60,
        redis_url: str = "redis://redis:6379/0",
        redis_enabled: bool = False,
    ) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.redis_url = redis_url
        self.redis_enabled = redis_enabled
        self._redis_client: Any = None
        self._memory_windows: dict[str, deque[float]] = {}

    def reset(self) -> None:
        """Clear in-memory sliding window state (useful in tests)."""
        self._memory_windows.clear()

    def _get_redis_client(self) -> Any:
        if not self.redis_enabled:
            return None
        if self._redis_client is not None:
            return self._redis_client
        try:
            import redis.asyncio as aioredis

            self._redis_client = aioredis.from_url(self.redis_url, decode_responses=True)
            return self._redis_client
        except Exception as exc:
            logger.warning("Redis rate limiter unavailable (%s); falling back to memory", exc)
            return None

    async def _check_redis(
        self,
        client: Any,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        now = time.time()
        window_start = now - window_seconds
        redis_key = f"ratelimit:{key}"

        pipe = client.pipeline()
        pipe.zremrangebyscore(redis_key, 0, window_start)
        pipe.zcard(redis_key)
        _, current_count = await pipe.execute()

        if int(current_count) >= limit:
            oldest = await client.zrange(redis_key, 0, 0, withscores=True)
            oldest_ts = float(oldest[0][1]) if oldest else now
            retry_after = max(1, int(math.ceil(oldest_ts + window_seconds - now)))
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                retry_after=retry_after,
            )

        member = f"{now:.6f}"
        pipe = client.pipeline()
        pipe.zadd(redis_key, {member: now})
        pipe.expire(redis_key, window_seconds + 1)
        await pipe.execute()

        remaining = max(0, limit - (int(current_count) + 1))
        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=remaining,
            retry_after=0,
        )

    def _check_memory(self, key: str, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.monotonic()
        window_start = now - window_seconds
        timestamps = self._memory_windows.setdefault(key, deque())

        while timestamps and timestamps[0] <= window_start:
            timestamps.popleft()

        if len(timestamps) >= limit:
            retry_after = max(1, int(math.ceil(timestamps[0] + window_seconds - now)))
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                retry_after=retry_after,
            )

        timestamps.append(now)
        remaining = max(0, limit - len(timestamps))
        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=remaining,
            retry_after=0,
        )

    async def check(
        self,
        key: str,
        limit: int | None = None,
        window_seconds: int | None = None,
    ) -> RateLimitResult:
        effective_limit = limit if limit is not None else self.limit
        effective_window = window_seconds if window_seconds is not None else self.window_seconds

        redis_client = self._get_redis_client()
        if redis_client is not None:
            try:
                return await self._check_redis(redis_client, key, effective_limit, effective_window)
            except Exception as exc:
                logger.warning("Redis rate limit check failed (%s); using in-memory fallback", exc)

        return self._check_memory(key, effective_limit, effective_window)

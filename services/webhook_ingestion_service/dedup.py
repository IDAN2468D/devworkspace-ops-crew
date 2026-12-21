"""Idempotent webhook deduplication backed by Redis with InMemory fallback."""

from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


def build_dedup_key(provider: str, delivery_id: str) -> str:
    """Build canonical dedup key scoped to (provider, delivery_id)."""
    clean_provider = (provider or "unknown").strip().lower()
    clean_delivery = (delivery_id or "").strip()
    return f"webhook:dedup:{clean_provider}:{clean_delivery}"


class InMemoryDedupStore:
    """Deterministic offline dedup store with TTL expiry (CI-safe)."""

    def __init__(self) -> None:
        self._entries: dict[str, float] = {}

    @property
    def backend(self) -> str:
        return "in_memory"

    def _prune_expired(self, now: float) -> None:
        expired = [key for key, expires_at in self._entries.items() if expires_at <= now]
        for key in expired:
            self._entries.pop(key, None)

    async def claim(self, provider: str, delivery_id: str, ttl_seconds: int = 86400) -> bool:
        """Atomically claim (provider, delivery_id). Returns True if new, False if duplicate."""
        key = build_dedup_key(provider, delivery_id)
        now = time.monotonic()
        existing = self._entries.get(key)
        if existing is not None:
            if existing > now:
                return False
            self._entries.pop(key, None)
        if len(self._entries) > 1024:
            self._prune_expired(now)
        self._entries[key] = now + max(1, int(ttl_seconds))
        return True

    async def exists(self, provider: str, delivery_id: str) -> bool:
        """Return True if (provider, delivery_id) is currently active in the dedup store."""
        key = build_dedup_key(provider, delivery_id)
        expires_at = self._entries.get(key)
        if expires_at is None:
            return False
        if expires_at <= time.monotonic():
            self._entries.pop(key, None)
            return False
        return True

    def reset(self) -> None:
        """Clear all stored dedup keys."""
        self._entries.clear()


class WebhookDedupStore:
    """Redis SET NX EX dedup store with automatic fallback to InMemoryDedupStore."""

    def __init__(
        self,
        *,
        redis_url: str = "redis://redis:6379/0",
        redis_enabled: bool = False,
        default_ttl_seconds: int = 86400,
        redis_client: Any | None = None,
    ) -> None:
        self.redis_url = redis_url
        self.redis_enabled = redis_enabled
        self.default_ttl_seconds = max(1, int(default_ttl_seconds))
        self._redis_client: Any | None = redis_client
        self._memory = InMemoryDedupStore()

    @property
    def backend(self) -> str:
        return "redis" if self._get_redis_client() is not None else self._memory.backend

    def _get_redis_client(self) -> Any | None:
        if self._redis_client is not None:
            return self._redis_client
        if not self.redis_enabled:
            return None
        try:
            import redis.asyncio as aioredis

            self._redis_client = aioredis.from_url(self.redis_url, decode_responses=True)
            return self._redis_client
        except Exception as exc:
            logger.warning("Redis dedup unavailable (%s); falling back to InMemoryDedupStore", exc)
            return None

    async def claim(
        self,
        provider: str,
        delivery_id: str,
        ttl_seconds: int | None = None,
    ) -> bool:
        """Claim (provider, delivery_id); returns True on first delivery, False on duplicate."""
        ttl = max(1, int(ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds))
        client = self._get_redis_client()
        if client is not None:
            key = build_dedup_key(provider, delivery_id)
            try:
                created = await client.set(key, "1", nx=True, ex=ttl)
                return bool(created)
            except Exception as exc:
                logger.warning("Redis dedup claim failed (%s); using InMemoryDedupStore", exc)
        return await self._memory.claim(provider, delivery_id, ttl_seconds=ttl)

    async def exists(self, provider: str, delivery_id: str) -> bool:
        """Check whether (provider, delivery_id) has already been claimed."""
        client = self._get_redis_client()
        if client is not None:
            key = build_dedup_key(provider, delivery_id)
            try:
                return bool(await client.exists(key))
            except Exception as exc:
                logger.warning("Redis dedup exists failed (%s); using InMemoryDedupStore", exc)
        return await self._memory.exists(provider, delivery_id)

    def reset(self) -> None:
        """Clear in-memory fallback state."""
        self._memory.reset()

    async def close(self) -> None:
        """Close underlying Redis client if one was created."""
        if self._redis_client is not None and hasattr(self._redis_client, "aclose"):
            try:
                await self._redis_client.aclose()
            except Exception as exc:
                logger.debug("Ignoring Redis close error: %s", exc)
        self._redis_client = None

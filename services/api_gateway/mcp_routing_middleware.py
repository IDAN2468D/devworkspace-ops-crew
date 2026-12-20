"""Header-driven ASGI middleware for MCP per-(tenant, tool) rate limiting & response caching."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from services.api_gateway.rate_limit import SlidingWindowRateLimiter
from shared.auth_utils import DEFAULT_TENANT_ID, decode_jwt_token

logger = logging.getLogger(__name__)
CACHEABLE_MCP_METHODS = frozenset({"tools/list", "prompts/list", "resources/list", "resources/templates/list", "resources/read"})


def is_mcp_routed_path(path: str) -> bool:
    clean = (path or "").rstrip("/") or "/"
    return clean in ("/mcp", "/api/v1/mcp") or clean.startswith(("/api/v1/mcp/", "/api/v1/mcp-server", "/mcp/"))


def _headers_map(scope: Scope) -> dict[str, str]:
    return {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}


def _resolve_tenant_id(headers: dict[str, str], jwt_secret: str, jwt_algorithm: str) -> str:
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            tid = str(decode_jwt_token(auth[7:].strip(), jwt_secret, jwt_algorithm).get("tenant_id") or "").strip()
            if tid:
                return tid
        except Exception:
            pass
    return headers.get("x-tenant-id", "").strip() or DEFAULT_TENANT_ID


class MCPResponseCache:
    """TTL response cache backed by optional Redis with tenant-isolated in-memory fallback."""

    def __init__(self, *, redis_url: str = "redis://redis:6379/0", redis_enabled: bool = False) -> None:
        self.redis_url, self.redis_enabled, self._redis = redis_url, redis_enabled, None
        self._mem: dict[str, tuple[bytes, str, str, float]] = {}

    def reset(self) -> None:
        self._mem.clear()

    def _get_redis(self) -> Any:
        if not self.redis_enabled:
            return None
        if self._redis is None:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(self.redis_url, decode_responses=False)
            except Exception as exc:
                logger.warning("Redis cache unavailable (%s); using in-memory MCP cache", exc)
                return None
        return self._redis

    @staticmethod
    def build_key(scope_name: str, tenant_id: str, method: str, mcp_name: str) -> str:
        safe = scope_name if scope_name in ("global", "tenant", "private") else "private"
        target = mcp_name or "*"
        return f"mcpcache:global:{method}:{target}" if safe == "global" else f"mcpcache:{safe}:{tenant_id}:{method}:{target}"

    async def lookup(self, tenant_id: str, method: str, mcp_name: str) -> tuple[bytes, str, str] | None:
        client = self._get_redis()
        for scope_name in ("private", "tenant", "global"):
            key = self.build_key(scope_name, tenant_id, method, mcp_name)
            if client is not None:
                try:
                    raw = await client.get(key)
                    if raw:
                        meta = json.loads(raw.decode("utf-8"))
                        return meta["body"].encode("latin1"), meta["content_type"], scope_name
                except Exception as exc:
                    logger.warning("Redis MCP cache get failed (%s); falling back to memory", exc)
            entry = self._mem.get(key)
            if entry is not None:
                body, ctype, stored_scope, exp = entry
                if time.time() < exp:
                    return body, ctype, stored_scope
                self._mem.pop(key, None)
        return None

    async def store(self, scope_name: str, tenant_id: str, method: str, mcp_name: str, body: bytes, content_type: str, ttl_ms: int) -> None:
        if ttl_ms <= 0:
            return
        key, ttl_s = self.build_key(scope_name, tenant_id, method, mcp_name), max(0.05, ttl_ms / 1000.0)
        client = self._get_redis()
        if client is not None:
            try:
                packed = json.dumps({"body": body.decode("latin1"), "content_type": content_type}).encode("utf-8")
                await client.setex(key, max(1, int(ttl_s)), packed)
                return
            except Exception as exc:
                logger.warning("Redis MCP cache set failed (%s); falling back to memory", exc)
        self._mem[key] = (body, content_type, scope_name, time.time() + ttl_s)


def _extract_cache_directive(body: bytes, resp_headers: dict[str, str], method: str) -> tuple[int, str]:
    if "no-store" in resp_headers.get("cache-control", "").lower():
        return 0, "private"
    ttl_ms, scope_name = 0, ("private" if method == "resources/read" else "tenant")
    try:
        parsed = json.loads(body.decode("utf-8"))
        target = parsed.get("result") if isinstance(parsed, dict) and isinstance(parsed.get("result"), dict) else parsed
        if isinstance(target, dict):
            raw_ttl = target.get("ttlMs")
            if isinstance(raw_ttl, (int, float)) and raw_ttl > 0:
                ttl_ms = int(raw_ttl)
            raw_scope = str(target.get("cacheScope") or "").strip().lower()
            if raw_scope in ("global", "tenant", "private"):
                scope_name = raw_scope
    except (ValueError, UnicodeDecodeError):
        pass
    return ttl_ms, scope_name


class MCPRoutingMiddleware:
    """Pure ASGI middleware enforcing header-only MCP rate limits & caching without body parsing."""

    def __init__(self, asgi_app: ASGIApp, *, settings: Any, rate_limiter: SlidingWindowRateLimiter, cache: MCPResponseCache | None = None) -> None:
        self.asgi_app, self.settings, self.rate_limiter = asgi_app, settings, rate_limiter
        self.cache = cache or MCPResponseCache(redis_url=settings.redis_url, redis_enabled=settings.redis_enabled)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_mcp_routed_path(scope.get("path", "")):
            await self.asgi_app(scope, receive, send)
            return
        headers = _headers_map(scope)
        mcp_method = headers.get("mcp-method", "").strip()
        mcp_name = headers.get("mcp-name", "").strip() or mcp_method or "default"
        tenant_id = _resolve_tenant_id(headers, self.settings.jwt_secret_key, self.settings.jwt_algorithm)
        extra: list[tuple[bytes, bytes]] = []

        if getattr(self.settings, "mcp_rate_limit_enabled", True):
            rl = await self.rate_limiter.check(
                key=f"mcp:{tenant_id}:{mcp_name}",
                limit=getattr(self.settings, "mcp_rate_limit_requests", 60),
                window_seconds=getattr(self.settings, "mcp_rate_limit_window_seconds", 60),
            )
            extra.extend([(b"x-ratelimit-limit", str(rl.limit).encode("latin1")), (b"x-ratelimit-remaining", str(rl.remaining).encode("latin1"))])
            if not rl.allowed:
                payload = json.dumps({"detail": f"MCP rate limit exceeded for ({tenant_id}, {mcp_name})."}).encode("utf-8")
                hdrs = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode("latin1")), (b"retry-after", str(rl.retry_after).encode("latin1")), *extra]
                await send({"type": "http.response.start", "status": 429, "headers": hdrs})
                await send({"type": "http.response.body", "body": payload})
                return

        cache_on = bool(getattr(self.settings, "mcp_cache_enabled", True)) and mcp_method in CACHEABLE_MCP_METHODS
        if cache_on and (cached := await self.cache.lookup(tenant_id, mcp_method, mcp_name)) is not None:
            c_body, c_type, c_scope = cached
            hdrs = [(b"content-type", c_type.encode("latin1")), (b"content-length", str(len(c_body)).encode("latin1")), (b"x-mcp-cache", b"HIT"), (b"x-mcp-cache-scope", c_scope.encode("latin1")), *extra]
            await send({"type": "http.response.start", "status": 200, "headers": hdrs})
            await send({"type": "http.response.body", "body": c_body})
            return

        captured: dict[str, Any] = {"status": 200, "headers": [], "chunks": []}

        async def _send_wrapper(message: Message) -> None:
            if not cache_on:
                if message["type"] == "http.response.start":
                    message = {**message, "headers": [*message.get("headers", []), *extra]}
                await send(message)
                return
            if message["type"] == "http.response.start":
                captured["status"], captured["headers"] = message["status"], list(message.get("headers", []))
            elif message["type"] == "http.response.body":
                captured["chunks"].append(message.get("body", b""))
                if not message.get("more_body", False):
                    full = b"".join(captured["chunks"])
                    raw_hdrs = {k.decode("latin1").lower(): v.decode("latin1") for k, v in captured["headers"]}
                    ttl_ms, scope_name = _extract_cache_directive(full, raw_hdrs, mcp_method)
                    if captured["status"] == 200 and ttl_ms > 0:
                        await self.cache.store(scope_name, tenant_id, mcp_method, mcp_name, full, raw_hdrs.get("content-type", "application/json"), ttl_ms)
                    hdrs = [*captured["headers"], (b"x-mcp-cache", b"MISS"), (b"x-mcp-cache-scope", scope_name.encode("latin1")), *extra]
                    await send({"type": "http.response.start", "status": captured["status"], "headers": hdrs})
                    await send({"type": "http.response.body", "body": full})

        await self.asgi_app(scope, receive, _send_wrapper)

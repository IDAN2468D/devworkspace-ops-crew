"""Distributed MCP URL-mode elicitation store with HMAC-SHA256 signing & in-memory fallback."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from shared.schemas_phase17 import ElicitationAction, ElicitationRequestState

logger = logging.getLogger(__name__)
SECRET_FIELD_TOKENS = ("password", "passwd", "api_key", "apikey", "token", "secret", "private_key", "credential")
VALID_ELICITATION_ACTIONS = frozenset({"accept", "decline", "cancel"})
ELICITATION_RPC_METHODS = frozenset({"elicitation/create", "elicitation/respond"})
REDIS_KEY_PREFIX = "mcp:elicit:"


def is_secret_field_name(name: str) -> bool:
    norm = (name or "").strip().lower().replace("-", "_")
    return any(tok in norm for tok in SECRET_FIELD_TOKENS)


def find_secret_fields(schema_json: dict[str, Any] | None) -> list[str]:
    found: set[str] = set()

    def _walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        props = node.get("properties")
        for key, sub in props.items() if isinstance(props, dict) else ():
            if is_secret_field_name(str(key)):
                found.add(str(key))
            _walk(sub)
        for key in ("items", "additionalProperties"):
            _walk(node.get(key))
        for key in ("allOf", "anyOf", "oneOf"):
            for sub in (node.get(key) if isinstance(node.get(key), list) else ()):
                _walk(sub)

    _walk(schema_json)
    return sorted(found)


def _norm_ts(val: Any) -> str:
    dt = val if isinstance(val, datetime) else datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return dt.replace(microsecond=0).isoformat()


def _canonical_payload(state: dict[str, Any]) -> bytes:
    subset = {k: (_norm_ts(state[k]) if k == "expires_at" else state.get(k)) for k in ("request_id", "tenant_id", "mode", "url", "purpose", "expires_at", "schema_json")}
    return json.dumps(subset, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def sign_request_state(state: dict[str, Any], secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), _canonical_payload(state), hashlib.sha256).hexdigest()


def verify_request_state_signature(state: ElicitationRequestState, secret: str) -> bool:
    return hmac.compare_digest(sign_request_state(state.model_dump(mode="json"), secret), state.signature)


def _validate_url(target_url: str) -> str:
    clean = (target_url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid elicitation URL '{target_url}': only http/https URLs are allowed.")
    return clean


def _redact_content(content: dict[str, Any] | None) -> dict[str, Any]:
    return {k: ("[REDACTED]" if is_secret_field_name(str(k)) else v) for k, v in (content or {}).items()} if isinstance(content, dict) else {}


class InMemoryElicitationStore:
    """Distributed elicitation store backed by optional Redis with automatic in-memory fallback."""

    def __init__(self, *, hmac_secret: str | None = None, default_ttl_seconds: int | None = None, redis_url: str = "redis://redis:6379/0", redis_enabled: bool = False) -> None:
        self._secret = hmac_secret or os.getenv("ELICITATION_HMAC_SECRET") or os.getenv("JWT_SECRET_KEY") or "dev-elicit-hmac-secret-change-in-prod"
        self.default_ttl_seconds = int(default_ttl_seconds or os.getenv("ELICITATION_TTL_SECONDS", "300"))
        self.redis_url, self.redis_enabled, self._redis = redis_url, redis_enabled, None
        self._memory: dict[str, tuple[str, float]] = {}

    def reset(self) -> None:
        self._memory.clear()

    def _get_redis(self) -> Any:
        if self.redis_enabled and self._redis is None:
            try:
                import redis.asyncio as aioredis

                self._redis = aioredis.from_url(self.redis_url, decode_responses=True)
            except Exception as exc:
                logger.warning("Redis unavailable for elicitation store (%s); using memory", exc)
        return self._redis if self.redis_enabled else None

    def _key(self, request_id: str) -> str:
        return f"{REDIS_KEY_PREFIX}{request_id}"
    async def _save(self, state: ElicitationRequestState, ttl_seconds: int) -> None:
        raw, client = state.model_dump_json(), self._get_redis()
        if client is not None:
            try:
                await client.setex(self._key(state.request_id), ttl_seconds, raw)
                return
            except Exception as exc:
                logger.warning("Redis setex failed (%s); falling back to memory", exc)
        self._memory[self._key(state.request_id)] = (raw, time.time() + ttl_seconds)

    async def _load(self, request_id: str) -> ElicitationRequestState | None:
        key, client, raw = self._key(request_id), self._get_redis(), None
        if client is not None:
            try:
                raw = await client.get(key)
            except Exception as exc:
                logger.warning("Redis get failed (%s); checking memory fallback", exc)
        if raw is None:
            entry = self._memory.get(key)
            if entry is None:
                return None
            raw, exp_ts = entry
            if time.time() >= exp_ts:
                self._memory.pop(key, None)
                return None
        return ElicitationRequestState.model_validate_json(raw)

    async def _create_state(self, tenant_id: str, mode: str, *, url: str | None = None, schema_json: dict[str, Any] | None = None, purpose: str = "", ttl_seconds: int | None = None) -> ElicitationRequestState:
        ttl = max(1, min(int(ttl_seconds or self.default_ttl_seconds), 3600))
        expires_dt = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=ttl)
        base = {"request_id": f"elicit_{uuid4().hex[:16]}", "tenant_id": tenant_id or "default", "mode": mode, "url": url, "schema_json": schema_json, "purpose": purpose[:500], "expires_at": expires_dt}
        state = ElicitationRequestState(**{**base, "signature": sign_request_state(base, self._secret)})
        await self._save(state, ttl)
        return state

    async def create_url_elicitation(self, tenant_id: str, target_url: str, purpose: str = "", *, ttl_seconds: int | None = None) -> ElicitationRequestState:
        return await self._create_state(tenant_id, "url", url=_validate_url(target_url), purpose=purpose, ttl_seconds=ttl_seconds)

    async def create_form_elicitation(self, tenant_id: str, schema_json: dict[str, Any], purpose: str = "", *, ttl_seconds: int | None = None) -> ElicitationRequestState:
        if secret_fields := find_secret_fields(schema_json):
            raise ValueError(f"Secret fields {secret_fields} are forbidden in 'form' mode elicitation; use 'url' mode instead.")
        return await self._create_state(tenant_id, "form", schema_json=schema_json, purpose=purpose, ttl_seconds=ttl_seconds)

    async def get_state(self, request_id: str) -> ElicitationRequestState | None:
        return await self._load(request_id)

    async def consume_elicitation_response(self, request_id: str, tenant_id: str, action: ElicitationAction, content: dict[str, Any] | None = None) -> dict[str, Any]:
        """Verify HMAC signature, tenant, and TTL, then consume idempotently."""
        if action not in VALID_ELICITATION_ACTIONS:
            raise ValueError(f"Unsupported elicitation action '{action}'.")
        state = await self._load(request_id)
        if state is None:
            raise LookupError(f"Elicitation request '{request_id}' not found or expired.")
        if not verify_request_state_signature(state, self._secret):
            raise PermissionError("Elicitation requestState HMAC signature verification failed.")
        if state.tenant_id != (tenant_id or "default"):
            raise PermissionError("Cross-tenant access to elicitation requestState denied.")
        now = datetime.now(UTC)
        exp = state.expires_at.replace(tzinfo=UTC) if state.expires_at.tzinfo is None else state.expires_at.astimezone(UTC)
        if now >= exp:
            self._memory.pop(self._key(request_id), None)
            raise LookupError(f"Elicitation request '{request_id}' has expired.")
        if state.consumed and state.consumed_action == action:
            return {"ok": True, "request_id": request_id, "tenant_id": state.tenant_id, "mode": state.mode, "action": action, "idempotent": True, "content": _redact_content(content)}
        if state.consumed:
            raise ValueError(f"Elicitation request '{request_id}' already consumed with action '{state.consumed_action}'.")
        await self._save(state.model_copy(update={"consumed": True, "consumed_action": action}), max(1, int((exp - now).total_seconds())))
        return {"ok": True, "request_id": request_id, "tenant_id": state.tenant_id, "mode": state.mode, "action": action, "idempotent": False, "content": _redact_content(content)}


ELICITATION_STORE = InMemoryElicitationStore()


async def create_url_elicitation(tenant_id: str, target_url: str, purpose: str = "", *, ttl_seconds: int | None = None, store: InMemoryElicitationStore | None = None) -> ElicitationRequestState:
    return await (store or ELICITATION_STORE).create_url_elicitation(tenant_id, target_url, purpose, ttl_seconds=ttl_seconds)


async def consume_elicitation_response(request_id: str, tenant_id: str, action: ElicitationAction, content: dict[str, Any] | None = None, *, store: InMemoryElicitationStore | None = None) -> dict[str, Any]:
    return await (store or ELICITATION_STORE).consume_elicitation_response(request_id, tenant_id, action, content)


async def handle_elicitation_rpc(method: str, params: dict[str, Any], *, tenant_id: str, default_base_url: str = "https://auth.devworkspace.local/elicit") -> dict[str, Any]:
    if method == "elicitation/create":
        mode, purpose, ttl = str(params.get("mode") or "form").strip().lower(), str(params.get("purpose") or ""), params.get("ttlSeconds")
        if mode == "url":
            state = await create_url_elicitation(tenant_id, str(params.get("url") or f"{default_base_url.rstrip('/')}/{uuid4().hex[:8]}"), purpose, ttl_seconds=ttl)
        elif mode == "form":
            state = await ELICITATION_STORE.create_form_elicitation(tenant_id, params.get("schema") or {}, purpose, ttl_seconds=ttl)
        else:
            raise ValueError(f"Unsupported elicitation mode '{mode}'. Use 'form' or 'url'.")
        return {"requestState": state.model_dump(mode="json")}
    return await consume_elicitation_response(str(params.get("requestId") or params.get("request_id") or ""), tenant_id, str(params.get("action") or "").strip().lower(), params.get("content"))  # type: ignore[arg-type]

"""Phase 19: MCP Gateway tools & HTTP/In-Memory clients for webhook_ingestion_service (:8010)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote
from uuid import uuid4

import httpx

from shared.rbac import Role, parse_role
from shared.schemas_phase19 import DLQEventRecord, DLQReplayRequest, DLQReplayResult

SUPPORTED_WEBHOOK_PROVIDERS: frozenset[str] = frozenset({"github", "gmail", "alertmanager", "whatsapp"})
WEBHOOK_HITL_POLICIES: dict[str, dict[str, Any]] = {
    "webhook_dlq_replay": {"action_type": "webhook_dlq_replay", "risk_level": "HIGH", "ttl_seconds": 900, "allow_auto_approve": False},
}


def _validate_event_id(event_id: str) -> str:
    clean = (event_id or "").strip()
    if not clean or len(clean) > 128 or ".." in clean or any(ch in clean for ch in ("/", "\\", "?", "#")) or any(ord(ch) < 32 for ch in clean):
        raise ValueError("Invalid DLQ event_id.")
    return clean


def _validate_provider(provider: str | None) -> str | None:
    if not provider:
        return None
    norm = provider.strip().lower()
    if norm not in SUPPORTED_WEBHOOK_PROVIDERS:
        raise ValueError(f"Unsupported webhook provider '{norm}'.")
    return norm


def _require_admin_if_supplied(caller_role: str | None) -> None:
    if caller_role is not None and parse_role(caller_role, default=Role.VIEWER) is not Role.ADMIN:
        raise PermissionError("MCP tool 'webhook_dlq_replay' requires 'admin' role.")


class WebhookClientProtocol(Protocol):
    async def list_dlq(self, *, provider: str | None = None, tenant_id: str = "default", include_replayed: bool = True, limit: int = 50) -> dict[str, Any]: ...
    async def replay_dlq(self, event_id: str, request: DLQReplayRequest, *, caller_role: str | None = None) -> dict[str, Any]: ...


class InMemoryWebhookIngestionClient:
    """Offline deterministic client for webhook DLQ listing and admin-gated replay."""

    def __init__(self, events: list[DLQEventRecord] | None = None) -> None:
        seed = events if events is not None else [
            DLQEventRecord(
                event_id="dlq-sample-001", original_topic="webhook.received", original_event_id="evt-sample-001",
                provider="github", error="downstream timeout", attempts=3, tenant_id="default",
            )
        ]
        self.events: dict[str, DLQEventRecord] = {ev.event_id: ev.model_copy(deep=True) for ev in seed}
        self.calls: list[dict[str, Any]] = []

    async def list_dlq(
        self, *, provider: str | None = None, tenant_id: str = "default", include_replayed: bool = True, limit: int = 50
    ) -> dict[str, Any]:
        clamped, norm_provider = max(1, min(int(limit), 200)), _validate_provider(provider)
        items = [
            ev for ev in self.events.values()
            if ev.tenant_id == tenant_id and (norm_provider is None or ev.provider == norm_provider) and (include_replayed or not ev.replayed)
        ][:clamped]
        self.calls.append({"op": "list_dlq", "provider": norm_provider, "tenant_id": tenant_id, "limit": clamped})
        return {"topic": "ops.dlq", "count": len(items), "events": [ev.model_dump(mode="json") for ev in items], "mode": "in_memory_fallback"}

    async def replay_dlq(self, event_id: str, request: DLQReplayRequest, *, caller_role: str | None = None) -> dict[str, Any]:
        _require_admin_if_supplied(caller_role)
        clean_id = _validate_event_id(event_id)
        rec = self.events.get(clean_id)
        self.calls.append({"op": "replay_dlq", "event_id": clean_id, "dry_run": request.dry_run, "tenant_id": request.tenant_id})
        if rec is None or rec.tenant_id != request.tenant_id:
            res = DLQReplayResult(event_id=clean_id, status="not_found", requested_by=request.requested_by, reason="DLQ event not found")
        elif rec.replayed:
            res = DLQReplayResult(event_id=clean_id, status="already_replayed", target_topic=rec.original_topic, requested_by=request.requested_by, reason="Event was already replayed")
        elif request.dry_run:
            res = DLQReplayResult(event_id=clean_id, status="dry_run", target_topic=request.target_topic or rec.original_topic, requested_by=request.requested_by, reason=request.reason)
        else:
            rec.replayed, rec.replayed_at, rec.replayed_by = True, datetime.now(UTC), request.requested_by
            res = DLQReplayResult(
                event_id=clean_id, status="replayed", target_topic=request.target_topic or rec.original_topic,
                replayed_event_id=f"rep_{uuid4().hex[:10]}", audit_event_id=f"aud_{uuid4().hex[:10]}",
                requested_by=request.requested_by, reason=request.reason,
            )
        return {**res.model_dump(mode="json"), "mode": "in_memory_fallback"}


class WebhookIngestionClient:
    """Async HTTP client talking to webhook_ingestion_service (:8010)."""

    def __init__(self, base_url: str, timeout_seconds: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    async def list_dlq(
        self, *, provider: str | None = None, tenant_id: str = "default", include_replayed: bool = True, limit: int = 50
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"tenant_id": tenant_id, "include_replayed": include_replayed, "limit": max(1, min(int(limit), 200))}
        if norm := _validate_provider(provider):
            params["provider"] = norm
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.get(f"{self.base_url}/api/v1/webhooks/dlq", params=params, headers={"X-Tenant-ID": tenant_id})
            resp.raise_for_status()
            return resp.json()

    async def replay_dlq(self, event_id: str, request: DLQReplayRequest, *, caller_role: str | None = None) -> dict[str, Any]:
        clean_id = _validate_event_id(event_id)
        headers: dict[str, str] = {"X-Tenant-ID": request.tenant_id}
        if caller_role is not None:
            headers["X-User-Role"] = caller_role.strip().lower()
        path = f"/api/v1/webhooks/dlq/{quote(clean_id, safe='')}/replay"
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(f"{self.base_url}{path}", json=request.model_dump(mode="json"), headers=headers)
            resp.raise_for_status()
            return resp.json()


def get_webhook_ingestion_client() -> WebhookClientProtocol:
    """Resolve live HTTP client when enabled+configured, else offline InMemoryWebhookIngestionClient."""
    enabled = os.getenv("WEBHOOK_INGESTION_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("WEBHOOK_INGESTION_SERVICE_URL", "").strip()
    if enabled and url:
        return WebhookIngestionClient(url, timeout_seconds=float(os.getenv("WEBHOOK_INGESTION_TIMEOUT_SECONDS", "15.0")))
    return InMemoryWebhookIngestionClient()


async def webhook_dlq_list(
    provider: str | None = None, include_replayed: bool = True, limit: int = 50, tenant_id: str = "default",
    *, client: WebhookClientProtocol | None = None,
) -> dict[str, Any]:
    """Read-Only tool: list webhook dead-letter (ops.dlq) events from webhook_ingestion_service."""
    return await (client or get_webhook_ingestion_client()).list_dlq(
        provider=provider, tenant_id=tenant_id, include_replayed=include_replayed, limit=limit,
    )


async def webhook_dlq_replay(
    event_id: str, target_topic: str | None = None, reason: str = "manual_replay", requested_by: str = "admin",
    hitl_approval_id: str | None = None, dry_run: bool = True, tenant_id: str = "default", caller_role: str | None = None,
    *, client: WebhookClientProtocol | None = None,
) -> dict[str, Any]:
    """HIGH HITL admin-only tool: preview or replay an ops.dlq event with audit trail."""
    _require_admin_if_supplied(caller_role)
    clean_id = _validate_event_id(event_id)
    req = DLQReplayRequest(
        target_topic=target_topic, reason=reason, requested_by=requested_by,
        tenant_id=tenant_id, hitl_approval_id=hitl_approval_id, dry_run=dry_run,
    )
    res = await (client or get_webhook_ingestion_client()).replay_dlq(clean_id, req, caller_role=caller_role)
    return {**res, "requires_hitl": True, "hitl_policy": WEBHOOK_HITL_POLICIES["webhook_dlq_replay"]}

"""Phase 19 HITL v2 action handler & dry-run preview for webhook DLQ replay."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from shared.rbac import Role, parse_role
from shared.schemas_phase19 import DLQReplayRequest

logger = logging.getLogger(__name__)

EXECUTED_PHASE19_ACTIONS: list[dict[str, Any]] = []


def _validate_event_id(event_id: str) -> str:
    clean = (event_id or "").strip()
    if (
        not clean
        or len(clean) > 128
        or ".." in clean
        or any(ch in clean for ch in ("/", "\\", "?", "#"))
        or any(ord(ch) < 32 for ch in clean)
    ):
        raise HTTPException(status_code=400, detail="Invalid or missing DLQ event_id.")
    return clean


def _call_live_webhook_ingestion(event_id: str, request: DLQReplayRequest, role: str) -> dict[str, Any] | None:
    """Invoke webhook_ingestion_service replay endpoint when WEBHOOK_INGESTION_ENABLED=true."""
    enabled = os.getenv("WEBHOOK_INGESTION_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("WEBHOOK_INGESTION_SERVICE_URL", "").strip()
    if not enabled or not base_url:
        return None
    timeout = float(os.getenv("WEBHOOK_INGESTION_TIMEOUT_SECONDS", "15.0"))
    url = f"{base_url.rstrip('/')}/api/v1/webhooks/dlq/{quote(event_id, safe='')}/replay"
    headers = {"Content-Type": "application/json", "X-User-Role": role, "X-Tenant-ID": request.tenant_id}
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, json=request.model_dump(mode="json"), headers=headers)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("webhook_ingestion_service returned %s: %s", exc.response.status_code, exc.response.text[:300])
        raise HTTPException(status_code=exc.response.status_code, detail="Webhook DLQ replay failed.") from exc
    except Exception as exc:
        logger.warning("webhook_ingestion_service unreachable: %s", exc)
        raise HTTPException(status_code=502, detail="Webhook ingestion service unreachable.") from exc


def build_phase19_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a transparent dry-run preview before admin HITL approval of DLQ replay."""
    event_id = str(payload.get("event_id") or "").strip()
    target_topic = str(payload.get("target_topic") or "original_topic")
    reason = str(payload.get("reason") or "manual_replay")
    dry_run = bool(payload.get("dry_run", False))
    summary = (
        f"[Webhook DLQ Replay] event='{event_id or 'unknown'}' -> topic='{target_topic}' "
        f"(dry_run={dry_run}; admin HIGH HITL)"
    )
    return {
        "kind": "phase19_webhook",
        "action_type": action_type,
        "event_id": event_id,
        "target_topic": target_topic,
        "reason": reason,
        "dry_run": dry_run,
        "requires_admin": True,
        "summary_line": summary,
    }


def execute_webhook_dlq_replay(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute admin-only HIGH-risk DLQ replay with offline dry-run fallback."""
    raw_role = payload.get("role") or payload.get("user_role") or payload.get("requested_by_role")
    if parse_role(raw_role, default=Role.VIEWER) is not Role.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="webhook_dlq_replay is restricted to 'admin' role only.",
        )
    event_id = _validate_event_id(str(payload.get("event_id") or ""))
    try:
        req = DLQReplayRequest(
            target_topic=str(payload["target_topic"]).strip() if payload.get("target_topic") else None,
            reason=str(payload.get("reason") or "manual_replay").strip(),
            requested_by=str(payload.get("requested_by") or "admin").strip(),
            tenant_id=str(payload.get("tenant_id") or "default").strip(),
            hitl_approval_id=str(payload["hitl_approval_id"]).strip() if payload.get("hitl_approval_id") else None,
            dry_run=bool(payload.get("dry_run", False)),
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid DLQ replay payload: {exc.errors()[:2]}") from exc

    live = _call_live_webhook_ingestion(event_id, req, Role.ADMIN.value)
    ref_id = f"p19_{uuid4().hex[:10]}"
    entry: dict[str, Any] = {
        "mode": "live" if live is not None else "dry_run",
        "action_type": "webhook_dlq_replay",
        "execution_ref": ref_id,
        "target": event_id,
        "event_id": event_id,
        "target_topic": req.target_topic or "original_topic",
        "reason": req.reason,
        "requested_by": req.requested_by,
        "tenant_id": req.tenant_id,
        "hitl_approval_id": req.hitl_approval_id,
        "risk_level": "HIGH",
        "executed": live is not None,
        "executed_at": datetime.now(UTC).isoformat(),
        "rollback_payload": {
            "reversible": False,
            "execution_ref": ref_id,
            "event_id": event_id,
            "note": "DLQ replay emits audit event webhook.dlq.replayed",
        },
    }
    if live is not None:
        entry["replay_result"] = live
    EXECUTED_PHASE19_ACTIONS.append(entry)
    return entry


PHASE19_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "webhook_dlq_replay": execute_webhook_dlq_replay,
}

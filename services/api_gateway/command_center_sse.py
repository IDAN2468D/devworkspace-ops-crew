"""API Gateway SSE stream, admin HITL decision, and Quick Macro triggers for Command Center v2."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from services.api_gateway.command_center_oref import (
    diff_oref_sse_events,
    fetch_oref_snapshot,
)
from services.api_gateway.command_center_router import (
    _extract_role_and_tenant,
    _fetch_pc_bridge_status,
    _fetch_pending_hitl,
)
from services.local_pc_bridge.clipboard_executors import build_clipboard_snapshot
from services.notification_service.services.macro_runner import preview_macro
from shared.rbac import Role


class SSEHitlDecisionRequest(BaseModel):
    """Decision payload supporting `{decision: 'approve'|'reject'}` or `{approve: bool}`."""

    decision: Literal["approve", "reject"] | None = None
    approve: bool | None = None
    note: str = Field(default="", max_length=300)
    reviewer: str = Field(default="control-plane-admin", min_length=1, max_length=80)


class MacroRunRequest(BaseModel):
    """Quick Macro invocation payload from the Command Center UI."""

    dry_run: bool = True
    chat_id: str = Field(default="", max_length=64)


def _format_sse(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def build_safe_snapshot(settings: Any) -> dict[str, Any]:
    """Build metadata-only Command Center snapshot (zero secrets, zero raw clipboard text)."""
    hitl = await _fetch_pending_hitl(settings.hitl_service_url, timeout_s=2.0)
    pc_bridge = await _fetch_pc_bridge_status(settings)
    oref = await fetch_oref_snapshot(settings, timeout_s=1.5)
    clip_meta = build_clipboard_snapshot()
    return {
        "ts": datetime.now(UTC).isoformat(),
        "services": {
            "hitl": "online" if hitl.get("online") else "offline",
            "pc_bridge": "online" if pc_bridge.get("online") else "offline",
            "oref_alerts": "online" if oref.get("online") else "offline",
        },
        "pc_bridge_online": bool(pc_bridge.get("online")),
        "pending_hitl_count": int(hitl.get("count") or 0),
        "active_alerts_count": int(oref.get("active_count") or 0),
        "oref": oref,
        "clipboard_meta": {
            "has_content": bool(clip_meta.get("has_content")),
            "char_count": int(clip_meta.get("char_count") or 0),
        },
    }


def _require_admin(request: Request, settings: Any) -> tuple[Role, str]:
    role, tenant_id = _extract_role_and_tenant(request, settings)
    if role is not Role.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="forbidden_admin_only",
        )
    return role, tenant_id


def create_command_center_sse_router(settings: Any) -> APIRouter:
    """Create Command Center v2 SSE + HITL + Quick Macro endpoints."""
    router = APIRouter(prefix="/api/v1/command-center", tags=["command-center-v2"])

    @router.get("/stream")
    async def command_center_stream(
        max_events: int = Query(default=0, ge=0, le=500),
        interval_seconds: float = Query(default=2.0, ge=0.05, le=30.0),
    ) -> StreamingResponse:
        async def _event_gen() -> AsyncIterator[str]:
            sent = 0
            prev_oref: dict[str, Any] | None = None
            while max_events == 0 or sent < max_events:
                snap = await build_safe_snapshot(settings)
                yield _format_sse("snapshot", snap)
                sent += 1
                if max_events > 0 and sent >= max_events:
                    break
                curr_oref = snap["oref"]
                for ev_name, ev_payload in diff_oref_sse_events(prev_oref, curr_oref):
                    yield _format_sse(ev_name, ev_payload)
                    sent += 1
                    if max_events > 0 and sent >= max_events:
                        break
                prev_oref = curr_oref
                if max_events > 0 and sent >= max_events:
                    break
                yield ": heartbeat\n\n"
                await asyncio.sleep(interval_seconds)

        return StreamingResponse(
            _event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
        )

    @router.post("/hitl/{action_id}/decision")
    async def decide_hitl_admin(
        action_id: str,
        body: SSEHitlDecisionRequest,
        request: Request,
    ) -> dict[str, Any]:
        role, tenant_id = _require_admin(request, settings)
        if body.decision is not None:
            approved = body.decision == "approve"
        elif body.approve is not None:
            approved = body.approve
        else:
            raise HTTPException(status_code=400, detail="decision ('approve'|'reject') is required.")
        url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}/decide"
        headers = {"X-User-Role": role.value, "X-Tenant-ID": tenant_id}
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    url,
                    json={"approve": approved, "reviewer": body.reviewer, "note": body.note},
                    headers=headers,
                )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"hitl-service unavailable ({type(exc).__name__})",
            ) from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text[:300])
        return {
            "ok": True,
            "action_id": action_id,
            "decision": "approve" if approved else "reject",
            "result": resp.json(),
        }

    @router.post("/macros/{macro_name}/run")
    async def run_macro_from_command_center(
        macro_name: str,
        body: MacroRunRequest,
        request: Request,
    ) -> dict[str, Any]:
        role, tenant_id = _require_admin(request, settings)
        aliases = {"dev_mode": "work", "morning_focus": "focus", "drive_mode": "drive"}
        resolved_name = aliases.get(macro_name.strip().lower(), macro_name.strip().lower())
        report = preview_macro(
            resolved_name,
            requested_by=f"command-center:{role.value}",
            tenant_id=tenant_id,
        )
        if report is None:
            raise HTTPException(status_code=404, detail=f"Unknown macro '{macro_name}'.")
        if body.dry_run:
            return {
                "ok": True,
                "status": "dry_run",
                "macro_name": macro_name,
                "resolved_macro": report.macro_name,
                "report": report.model_dump(mode="json"),
            }
        # Non-dry-run from browser stays HITL-gated without side effects unless explicitly dispatched.
        if os.getenv("COMMAND_CENTER_LIVE_MACROS", "false").lower() not in {"1", "true", "yes"}:
            return {
                "ok": True,
                "status": "hitl_required",
                "macro_name": report.macro_name,
                "report": report.model_dump(mode="json"),
            }
        return {"ok": True, "status": "queued", "macro_name": report.macro_name, "report": report.model_dump(mode="json")}

    return router

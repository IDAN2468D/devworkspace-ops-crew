"""AG-UI Time-Travel Fork-and-Replay SSE endpoint with RBAC (developer/admin)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from services.api_gateway.ag_ui_router import A2UIComponent, A2UISurface, sanitize_a2ui_surface
from shared.auth_utils import DEFAULT_TENANT_ID, decode_jwt_token
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.rbac import Role, parse_role
from shared.schemas_phase17 import TimeTravelForkRequest
from shared.tracing import inject_trace_headers

FORK_ALLOWED_ROLES = frozenset({Role.DEVELOPER, Role.ADMIN})


def _sse_frame(event_type: str, run_id: str, thread_id: str, payload: dict[str, Any]) -> str:
    envelope = {"type": event_type, "run_id": run_id, "thread_id": thread_id, "timestamp": datetime.now(UTC).isoformat(), **payload}
    return f"event: {event_type}\ndata: {json.dumps(envelope, ensure_ascii=False)}\n\n"


def _authorize_fork_request(request: Request, settings: Any) -> tuple[str, str]:
    """Enforce developer/admin RBAC and return verified (role, tenant_id)."""
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        claims = decode_jwt_token(token, settings.jwt_secret_key, settings.jwt_algorithm)
        role = parse_role(claims.get("role"), default=Role.VIEWER)
        tenant_id = str(claims.get("tenant_id") or DEFAULT_TENANT_ID).strip() or DEFAULT_TENANT_ID
    else:
        raw_role = request.headers.get("x-user-role", "").strip()
        if not raw_role:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required for AG-UI time-travel fork (developer or admin).",
            )
        role = parse_role(raw_role, default=Role.VIEWER)
        tenant_id = request.headers.get("x-tenant-id", "").strip() or DEFAULT_TENANT_ID
    if role not in FORK_ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role.value}' is forbidden from AG-UI time-travel fork.",
        )
    return role.value, tenant_id


def _build_json_patch(state_delta: dict[str, Any]) -> list[dict[str, Any]]:
    patch: list[dict[str, Any]] = []
    for key, change in (state_delta or {}).items():
        if isinstance(change, dict) and "to" in change:
            op = "add" if change.get("from") is None else "replace"
            patch.append({"op": op, "path": f"/{key}", "value": change["to"]})
        else:
            patch.append({"op": "replace", "path": f"/{key}", "value": change})
    return patch


def _build_diff_surface(diff: dict[str, Any]) -> A2UISurface:
    orig_model = str(diff.get("original_model") or "default")
    used_model = str(diff.get("model_used") or orig_model)
    token_delta = int(diff.get("token_delta") or 0)
    score_delta = float(diff.get("score_delta") or 0.0)
    added = diff.get("tool_calls_added") or []
    removed = diff.get("tool_calls_removed") or []
    surface = A2UISurface(
        surface_id=f"surf-fork-{str(diff.get('fork_id') or uuid4().hex[:8])[:16]}",
        kind="audit_replay_diff",
        title="Time-Travel Fork Diff",
        subtitle=f"Trace {diff.get('trace_id')} @ step {diff.get('step_index')} (dry_run={diff.get('dry_run', True)})",
        risk_level="LOW" if diff.get("dry_run", True) else "HIGH",
        components=[
            A2UIComponent(id="f-model", type="diff_row", label="Model Override", value=f"{orig_model} -> {used_model}", status="info"),
            A2UIComponent(id="f-tokens", type="diff_row", label="Token Delta", value=f"{token_delta:+d}", status="ok" if token_delta <= 0 else "warn"),
            A2UIComponent(id="f-score", type="diff_row", label="Score Delta", value=f"{score_delta:+.4f}", status="ok" if score_delta >= 0 else "danger"),
            A2UIComponent(id="f-tools", type="diff_row", label="Tool Diff", value=f"+{len(added)} / -{len(removed)}", status="warn" if (added or removed) else "ok"),
        ],
    )
    return sanitize_a2ui_surface(surface)


def create_ag_ui_timetravel_router(settings: Any) -> APIRouter:
    """Create POST /api/v1/ag-ui/fork streaming AG-UI SSE events from audit-service."""
    tt_router = APIRouter(prefix="/api/v1/ag-ui", tags=["ag-ui-timetravel"])

    @tt_router.post("/fork")
    async def fork_ag_ui_trace(req: TimeTravelForkRequest, request: Request) -> StreamingResponse:
        role, tenant_id = _authorize_fork_request(request, settings)
        headers = inject_trace_headers({
            "X-Tenant-ID": tenant_id,
            "X-User-Role": role,
            CORRELATION_ID_HEADER: get_correlation_id() or uuid4().hex,
        })
        url = f"{settings.audit_service_url.rstrip('/')}/audit/traces/{req.trace_id}/fork"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, json=req.model_dump(mode="json"), headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"audit-service unreachable for fork: {exc}") from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)

        diff = resp.json()
        fork_id = str(diff.get("fork_id") or f"fork_{uuid4().hex[:8]}")
        thread_id = f"tt-{req.trace_id}"
        patch = _build_json_patch(diff.get("state_delta") or {})
        surface = _build_diff_surface(diff)

        async def _stream() -> AsyncIterator[str]:
            yield _sse_frame("RUN_STARTED", fork_id, thread_id, {"trace_id": req.trace_id, "step_index": req.step_index, "dry_run": req.dry_run, "model_used": diff.get("model_used"), "role": role})
            yield _sse_frame("STATE_DELTA", fork_id, thread_id, {"delta": patch, "state_delta": diff.get("state_delta") or {}})
            yield _sse_frame("A2UI_SURFACE_UPDATE", fork_id, thread_id, {"surface": surface.model_dump(mode="json")})
            yield _sse_frame("RUN_FINISHED", fork_id, thread_id, {"status": "completed", "dry_run": req.dry_run, "diff": diff})

        return StreamingResponse(
            _stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return tt_router

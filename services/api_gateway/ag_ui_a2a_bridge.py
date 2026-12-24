"""AG-UI <-> A2A Live Handoff Bridge & Editable HITL Interrupt Resume Router (Phase 30A)."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from services.api_gateway.a2a_router import (
    _A2A_TASKS,
    _CREATE_ROLES,
    _extract_a2a_identity,
    update_a2a_task_status,
)
from services.api_gateway.ag_ui_router import (
    A2UIComponent,
    A2UISurface,
    _scan_for_html,
    _sse_frame,
    sanitize_a2ui_surface,
)
from shared.auth_utils import DEFAULT_TENANT_ID
from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_AGUI_A2A_HANDOFF, TOPIC_AGUI_A2A_RESUMED
from shared.schemas_phase7 import A2ATaskState
from shared.schemas_phase30_handoff import (
    A2AHandoffEvent,
    A2AHandoffStreamRequest,
    AGUIResumeInterruptRequest,
    AGUIResumeInterruptResponse,
)

_HANDOFF_LOG: deque[A2AHandoffEvent] = deque(maxlen=250)


def reset_handoff_store() -> None:
    """Clear in-memory handoff events (for deterministic unit tests)."""
    _HANDOFF_LOG.clear()


def record_handoff_event(event: A2AHandoffEvent) -> None:
    """Append a structured A2A handoff event to the bounded ring buffer."""
    _HANDOFF_LOG.append(event)


def list_handoff_events(
    *, task_id: str | None = None, tenant_id: str = DEFAULT_TENANT_ID
) -> list[dict[str, Any]]:
    """Return tenant-scoped handoff events (optionally filtered by task_id)."""
    tid = tenant_id or DEFAULT_TENANT_ID
    items = [e for e in _HANDOFF_LOG if e.tenant_id == tid and (not task_id or e.task_id == task_id)]
    return [e.model_dump(mode="json") for e in items]


def _build_handoff_surface(ev: A2AHandoffEvent) -> A2UISurface:
    tools_label = ", ".join(p.tool_name for p in ev.mcp_provenance) or "none"
    comps = [
        A2UIComponent(id="hf-route", type="card", label="A2A Handoff", value=f"{ev.source_agent} -> {ev.target_agent}", status=ev.status),
        A2UIComponent(id="hf-prov", type="badge", label="MCP Provenance", value=tools_label, status="info"),
        A2UIComponent(id="hf-params", type="metric", label="Proposed Params", value=json.dumps(ev.proposed_params, ensure_ascii=False)[:480]),
    ]
    if ev.hitl_action_id:
        comps.extend([
            A2UIComponent(id="hf-edit", type="action_button", label="Edit & Resume", action_id="a2a.resume", status="ok"),
            A2UIComponent(id="hf-reject", type="action_button", label="Reject Task", action_id="a2a.reject", status="danger"),
        ])
    return sanitize_a2ui_surface(
        A2UISurface(
            surface_id=f"surf-a2a-{ev.handoff_id[:8]}",
            kind="hitl_v2_approval",
            title=f"A2A Handoff: {ev.source_agent} -> {ev.target_agent}",
            subtitle=f"Task {ev.task_id} ({ev.status})",
            risk_level=ev.risk_level,
            components=comps,
        )
    )


def _compute_param_diff(original: dict[str, Any], edited: dict[str, Any]) -> dict[str, dict[str, Any]]:
    keys = sorted(set(original.keys()) | set(edited.keys()))
    return {k: {"before": original.get(k), "after": edited.get(k)} for k in keys if original.get(k) != edited.get(k)}


def create_ag_ui_a2a_bridge_router(settings: Any, event_bus: KafkaEventBus) -> APIRouter:
    """Create the AG-UI <-> A2A bridge router mounted on api-gateway."""
    router = APIRouter(prefix="/api/v1/ag-ui/a2a", tags=["ag-ui-a2a"])

    @router.post("/stream")
    async def stream_a2a_handoff(payload: A2AHandoffStreamRequest, request: Request) -> StreamingResponse:
        _, caller_tenant = _extract_a2a_identity(request, settings, _CREATE_ROLES)
        effective_tenant = caller_tenant if caller_tenant != DEFAULT_TENANT_ID else (payload.tenant_id or DEFAULT_TENANT_ID)
        try:
            _scan_for_html(payload.model_dump(mode="python"))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"error_code": "INVALID_SURFACE_PAYLOAD", "message": str(exc)},
            ) from exc

        is_hitl = payload.requires_hitl or payload.risk_level in {"HIGH", "CRITICAL"}
        run_id = f"run-{uuid4().hex[:10]}"
        thread_id = payload.thread_id or f"thr-{uuid4().hex[:8]}"
        hitl_action_id = f"hitl_{uuid4().hex[:10]}" if is_hitl else None
        task_status = "input-required" if is_hitl else "completed"
        task = A2ATaskState(
            tenant_id=effective_tenant,
            status=task_status,
            hitl_action_id=hitl_action_id,
            artifacts=[{"type": "proposed_params", "params": payload.proposed_params}],
        )
        _A2A_TASKS[task.task_id] = task

        handoff = A2AHandoffEvent(
            handoff_id=f"hf-{uuid4().hex[:10]}",
            task_id=task.task_id,
            run_id=run_id,
            thread_id=thread_id,
            tenant_id=effective_tenant,
            source_agent=payload.source_agent,
            target_agent=payload.target_agent,
            status=task_status,
            risk_level=payload.risk_level,
            hitl_action_id=hitl_action_id,
            proposed_params=payload.proposed_params,
            mcp_provenance=payload.mcp_provenance,
        )
        surface = _build_handoff_surface(handoff)
        record_handoff_event(handoff)
        await event_bus.publish(
            topic=TOPIC_AGUI_A2A_HANDOFF,
            event_type=TOPIC_AGUI_A2A_HANDOFF,
            key=task.task_id,
            payload=handoff.model_dump(mode="json"),
        )

        async def _events() -> AsyncIterator[str]:
            yield _sse_frame("RUN_STARTED", run_id, thread_id, {"task_id": task.task_id, "agent_role": payload.source_agent})
            yield _sse_frame("A2A_HANDOFF", run_id, thread_id, handoff.model_dump(mode="json"))
            yield _sse_frame("MCP_PROVENANCE", run_id, thread_id, {"task_id": task.task_id, "records": [p.model_dump(mode="json") for p in payload.mcp_provenance]})
            yield _sse_frame("A2UI_SURFACE_UPDATE", run_id, thread_id, {"surface": surface.model_dump(mode="json")})
            if is_hitl:
                yield _sse_frame("HITL_INTERRUPT", run_id, thread_id, {"task_id": task.task_id, "status": "input-required", "hitl_action_id": hitl_action_id, "risk_level": payload.risk_level, "allow_auto_approve": False})
            yield _sse_frame("RUN_FINISHED", run_id, thread_id, {"task_id": task.task_id, "status": task_status})

        return StreamingResponse(_events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @router.post("/tasks/{task_id}/resume", response_model=AGUIResumeInterruptResponse)
    async def resume_a2a_interrupt(task_id: str, req: AGUIResumeInterruptRequest, request: Request) -> AGUIResumeInterruptResponse:
        _, caller_tenant = _extract_a2a_identity(request, settings, _CREATE_ROLES)
        task = _A2A_TASKS.get(task_id)
        if task is None or task.tenant_id != caller_tenant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error_code": "TASK_NOT_FOUND", "message": f"A2A task '{task_id}' not found."})
        if task.status != "input-required":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error_code": "TASK_NOT_PAUSED", "message": f"Task '{task_id}' status is '{task.status}', expected 'input-required'."})
        try:
            _scan_for_html(req.model_dump(mode="python"))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"error_code": "INVALID_SURFACE_PAYLOAD", "message": str(exc)}) from exc
        if req.decision == "approve" and not req.hitl_approved:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error_code": "HITL_APPROVAL_REQUIRED", "message": "Explicit HITL approval (hitl_approved=true) is required to resume."})

        original = next((a.get("params", {}) for a in task.artifacts if a.get("type") == "proposed_params"), {})
        merged = {**original, **req.edited_params} if req.decision == "approve" else original
        diff = _compute_param_diff(original, merged)
        new_status = "completed" if req.decision == "approve" else "rejected"
        updated = update_a2a_task_status(
            task_id, new_status, hitl_action_id=task.hitl_action_id,
            artifacts=[*task.artifacts, {"type": "hitl_resume_audit", "decision": req.decision, "param_diff": diff, "note": req.note, "at": datetime.now(UTC).isoformat()}],
        )
        resp = AGUIResumeInterruptResponse(
            resumed_task_id=updated.task_id, tenant_id=updated.tenant_id, status=updated.status,
            decision=req.decision, hitl_action_id=updated.hitl_action_id, edited_params_applied=merged, param_diff=diff,
        )
        await event_bus.publish(topic=TOPIC_AGUI_A2A_RESUMED, event_type=TOPIC_AGUI_A2A_RESUMED, key=task_id, payload=resp.model_dump(mode="json"))
        return resp

    return router

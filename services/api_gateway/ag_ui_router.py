"""AG-UI (SSE) + A2UI (Declarative JSON Surfaces) Router for the Ops Control Plane."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/ag-ui", tags=["ag-ui"])

SurfaceKind = Literal["hitl_v2_approval", "apev_dag_status", "kg_blast_radius", "audit_replay_diff"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
ComponentType = Literal["card", "badge", "metric", "dag_node", "graph_edge", "diff_row", "action_button", "text"]

_HTML_OR_XSS_RE = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>|javascript\s*:|on[a-z]+\s*=", re.IGNORECASE)


class A2UIComponent(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    type: ComponentType
    label: str = Field(..., min_length=1, max_length=240)
    value: str | None = Field(default=None, max_length=500)
    status: str | None = Field(default=None, max_length=40)
    action_id: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class A2UISurface(BaseModel):
    surface_id: str = Field(..., min_length=1, max_length=64)
    kind: SurfaceKind
    title: str = Field(..., min_length=1, max_length=160)
    subtitle: str = Field(default="", max_length=240)
    risk_level: RiskLevel = "LOW"
    components: list[A2UIComponent] = Field(default_factory=list)


class A2UIDemoResponse(BaseModel):
    protocol: str = "a2ui/1.0"
    generated_at: str
    surfaces: list[A2UISurface]


class AGUIStreamRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    thread_id: str | None = None
    risk_level: RiskLevel = "MEDIUM"
    agent_role: str = Field(default="OpsSupervisor", max_length=64)
    surface_kind: SurfaceKind = "hitl_v2_approval"


def _scan_for_html(value: Any, path: str = "root") -> None:
    if isinstance(value, str):
        if _HTML_OR_XSS_RE.search(value):
            raise ValueError(f"Raw HTML/script content rejected at {path}.")
    elif isinstance(value, dict):
        for key, item in value.items():
            _scan_for_html(str(key), f"{path}.key")
            _scan_for_html(item, f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _scan_for_html(item, f"{path}[{idx}]")


def sanitize_a2ui_surface(surface: A2UISurface | dict[str, Any]) -> A2UISurface:
    """Validate an A2UI surface and reject any raw HTML tags or script/XSS payloads."""
    raw = surface.model_dump(mode="python") if isinstance(surface, A2UISurface) else surface
    _scan_for_html(raw)
    return A2UISurface.model_validate(raw)


def _build_demo_surfaces() -> list[A2UISurface]:
    surfaces = [
        A2UISurface(
            surface_id="surf-hitl-v2-001",
            kind="hitl_v2_approval",
            title="HITL v2 Approval Gate",
            subtitle="Production rollout requires human approval (Risk: HIGH)",
            risk_level="HIGH",
            components=[
                A2UIComponent(id="h-action", type="metric", label="Target Action", value="kubectl rollout restart deploy/api-gateway"),
                A2UIComponent(id="h-risk", type="badge", label="Risk Score", value="0.86 / HIGH", status="warn"),
                A2UIComponent(id="h-approve", type="action_button", label="Approve", action_id="hitl.approve", status="ok"),
                A2UIComponent(id="h-edit", type="action_button", label="Edit Params", action_id="hitl.edit", status="info"),
                A2UIComponent(id="h-reject", type="action_button", label="Reject", action_id="hitl.reject", status="danger"),
            ],
        ),
        A2UISurface(
            surface_id="surf-apev-dag-001",
            kind="apev_dag_status",
            title="APEV Pipeline DAG",
            subtitle="Architect -> Planner -> Executor -> Verifier",
            risk_level="LOW",
            components=[
                A2UIComponent(id="n-arch", type="dag_node", label="Architect", value="120ms", status="completed"),
                A2UIComponent(id="n-plan", type="dag_node", label="Planner", value="185ms", status="completed"),
                A2UIComponent(id="n-exec", type="dag_node", label="Executor", value="410ms", status="running"),
                A2UIComponent(id="n-verf", type="dag_node", label="Verifier", value="pending", status="queued"),
            ],
        ),
        A2UISurface(
            surface_id="surf-kg-blast-001",
            kind="kg_blast_radius",
            title="Bi-Temporal KG Blast Radius",
            subtitle="2-hop impact graph for api-gateway (valid_from 2026-01-01)",
            risk_level="HIGH",
            components=[
                A2UIComponent(id="e-1", type="graph_edge", label="api-gateway -> ops-agent-service", value="hop=1 | weight=0.92", status="critical", metadata={"valid_from": "2026-01-01T00:00:00Z", "valid_to": None}),
                A2UIComponent(id="e-2", type="graph_edge", label="api-gateway -> hitl-service", value="hop=1 | weight=0.88", status="warn", metadata={"valid_from": "2026-01-01T00:00:00Z", "valid_to": None}),
                A2UIComponent(id="e-3", type="graph_edge", label="ops-agent-service -> mcp-server-service", value="hop=2 | weight=0.71", status="info", metadata={"valid_from": "2026-02-15T00:00:00Z", "valid_to": None}),
            ],
        ),
        A2UISurface(
            surface_id="surf-audit-replay-001",
            kind="audit_replay_diff",
            title="Audit Replay Comparison",
            subtitle="Deterministic replay vs production trace #run-9042",
            risk_level="MEDIUM",
            components=[
                A2UIComponent(id="d-1", type="diff_row", label="Policy Verdict", value="ALLOW -> REQUIRE_HITL", status="warn"),
                A2UIComponent(id="d-2", type="diff_row", label="Tool Call Sequence", value="3/3 matched", status="ok"),
                A2UIComponent(id="d-3", type="diff_row", label="Token Cost Delta", value="-14.2% ($0.0041)", status="ok"),
            ],
        ),
    ]
    return [sanitize_a2ui_surface(item) for item in surfaces]


def _sse_frame(event_type: str, run_id: str, thread_id: str, payload: dict[str, Any]) -> str:
    envelope = {"type": event_type, "run_id": run_id, "thread_id": thread_id, "timestamp": datetime.now(UTC).isoformat(), **payload}
    return f"event: {event_type}\ndata: {json.dumps(envelope, ensure_ascii=False)}\n\n"


@router.get("/surfaces/demo", response_model=A2UIDemoResponse)
async def get_demo_surfaces() -> A2UIDemoResponse:
    """Return validated declarative A2UI surfaces for the Ops Control Plane."""
    return A2UIDemoResponse(generated_at=datetime.now(UTC).isoformat(), surfaces=_build_demo_surfaces())


@router.post("/stream")
async def stream_ag_ui_run(req: AGUIStreamRequest) -> StreamingResponse:
    """Stream standard AG-UI Server-Sent Events (SSE) with embedded A2UI surface updates."""
    run_id = f"run-{uuid4().hex[:10]}"
    thread_id = req.thread_id or f"thr-{uuid4().hex[:8]}"
    surfaces_by_kind = {s.kind: s for s in _build_demo_surfaces()}
    selected = surfaces_by_kind[req.surface_kind].model_copy(update={"risk_level": req.risk_level})
    sanitized = sanitize_a2ui_surface(selected)
    is_high_risk = req.risk_level in {"HIGH", "CRITICAL"}

    async def _event_generator() -> AsyncIterator[str]:
        yield _sse_frame("RUN_STARTED", run_id, thread_id, {"agent_role": req.agent_role, "risk_level": req.risk_level})
        yield _sse_frame("STATE_SNAPSHOT", run_id, thread_id, {"state": {"phase": "planning", "active_surface": sanitized.kind}})
        yield _sse_frame("TOOL_CALL_START", run_id, thread_id, {"tool_name": "ops_control_plane_evaluate", "args": {"surface_kind": sanitized.kind}})
        yield _sse_frame("A2UI_SURFACE_UPDATE", run_id, thread_id, {"surface": sanitized.model_dump(mode="json")})
        if is_high_risk:
            yield _sse_frame("HITL_INTERRUPT", run_id, thread_id, {"requires_approval": True, "risk_level": req.risk_level, "surface_id": sanitized.surface_id, "reason": "High-risk operation paused at HITL v2 gate."})
        yield _sse_frame("TEXT_MESSAGE_CONTENT", run_id, thread_id, {"delta": f"[{req.agent_role}] Processed control-plane request for {sanitized.kind}."})
        yield _sse_frame("RUN_FINISHED", run_id, thread_id, {"status": "paused_for_hitl" if is_high_risk else "completed"})

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

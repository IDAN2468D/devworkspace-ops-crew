"""AG-UI Time-Travel Debugger: checkpoint extraction & safe fork-and-replay diffing."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Header, HTTPException, Query

from services.audit_service.replay import compute_unified_diff
from shared.schemas import AgentRunTrace, AuditEventRecord
from shared.schemas_phase17 import TimeTravelDiffResult, TimeTravelForkRequest

_LITE_MODELS = ("flash-lite", "lite", "mini")
_PRO_MODELS = ("pro", "opus", "ultra")


def _as_iso(ts: Any) -> str:
    return ts.isoformat() if hasattr(ts, "isoformat") else str(ts)


def _estimate_model_profile(orig_model: str, override_model: str | None) -> tuple[int, float]:
    target = (override_model or orig_model or "gemini-2.5-flash").lower()
    base = (orig_model or "gemini-2.5-flash").lower()
    if target == base:
        return 0, 0.0
    if any(k in target for k in _LITE_MODELS):
        return -180, -0.02
    if any(k in target for k in _PRO_MODELS):
        return 140, 0.06
    return -40, 0.02


def extract_checkpoints(events: list[AuditEventRecord], runs: list[AgentRunTrace]) -> list[dict[str, Any]]:
    """Build ordered step checkpoints from persisted domain events and agent run snapshots."""
    combined: list[tuple[str, str, Any]] = [
        *[( _as_iso(e.timestamp), "event", e) for e in events],
        *[(_as_iso(r.created_at), "agent_run", r) for r in runs],
    ]
    combined.sort(key=lambda item: item[0])

    checkpoints: list[dict[str, Any]] = []
    acc_tools: list[str] = []
    state: dict[str, Any] = {"phase": "init", "status": "started", "guardrail_blocked": False, "model": "gemini-2.5-flash"}
    last_prompt, last_output, last_run_id, last_agent = "", "", "", "OpsSupervisor"

    for idx, (ts_iso, kind, item) in enumerate(combined):
        if kind == "event":
            payload = item.payload if isinstance(item.payload, dict) else {}
            state = {**state, "last_event_type": item.event_type, "phase": item.event_type.split(".")[0]}
            if payload.get("model"):
                state["model"] = str(payload["model"])
            if payload.get("status"):
                state["status"] = str(payload["status"])
            if payload.get("prompt"):
                last_prompt = str(payload["prompt"])
            if payload.get("tool_name") and str(payload["tool_name"]) not in acc_tools:
                acc_tools.append(str(payload["tool_name"]))
            checkpoints.append({
                "step_index": idx, "kind": "event", "timestamp": ts_iso, "event_id": item.event_id,
                "event_type": item.event_type, "run_id": last_run_id, "agent_name": last_agent,
                "model": state["model"], "prompt": last_prompt, "output": last_output,
                "tool_calls": list(acc_tools), "cost_usd": float(payload.get("cost_usd") or 0.0),
                "latency_ms": float(payload.get("latency_ms") or 0.0), "status": state["status"], "state": dict(state),
            })
        else:
            last_run_id, last_agent, last_prompt, last_output = item.run_id, item.agent_name, item.prompt, item.output
            for t in item.tool_calls:
                if t not in acc_tools:
                    acc_tools.append(t)
            state = {**state, "phase": "completed", "status": item.status, "agent_name": item.agent_name, "guardrail_blocked": item.guardrail_blocked}
            checkpoints.append({
                "step_index": idx, "kind": "agent_run", "timestamp": ts_iso, "event_id": item.run_id,
                "event_type": "agent_run", "run_id": item.run_id, "agent_name": item.agent_name,
                "model": state["model"], "prompt": item.prompt, "output": item.output,
                "tool_calls": list(acc_tools), "cost_usd": float(item.cost_usd),
                "latency_ms": float(item.latency_ms), "status": item.status, "state": dict(state),
            })
    return checkpoints


async def fork_trace_replay(store: Any, tenant_id: str, req: TimeTravelForkRequest) -> TimeTravelDiffResult:
    """Restore trace state at step_index, apply state_patch/model_override, and return diff."""
    events, runs = await store.get_trace_timeline(tenant_id, req.trace_id)
    if not events and not runs:
        raise LookupError(f"Trace '{req.trace_id}' not found for tenant '{tenant_id}'")
    checkpoints = extract_checkpoints(events, runs)
    if req.step_index < 0 or req.step_index >= len(checkpoints):
        raise ValueError(f"step_index {req.step_index} out of range (0..{len(checkpoints) - 1})")

    cp = checkpoints[req.step_index]
    orig_state = dict(cp["state"])
    orig_model = str(cp["model"])
    model_used = req.model_override or orig_model
    orig_tools = list(cp["tool_calls"])
    forked_tools = list(orig_tools)

    patch_tools = req.state_patch.get("tool_calls") if isinstance(req.state_patch, dict) else None
    if isinstance(patch_tools, list):
        forked_tools = [str(t) for t in patch_tools]
    elif req.state_patch.get("skip_write_tools"):
        forked_tools = [t for t in orig_tools if "send" not in t and "delete" not in t]

    added = [t for t in forked_tools if t not in orig_tools]
    removed = [t for t in orig_tools if t not in forked_tools]
    token_delta, score_delta = _estimate_model_profile(orig_model, req.model_override)
    if req.state_patch:
        token_delta += len(req.state_patch) * 25
        score_delta = round(score_delta + (0.03 if req.dry_run else 0.01), 4)

    orig_out = str(cp["output"] or "")
    patch_note = f" patch_keys={sorted(req.state_patch.keys())}" if req.state_patch else ""
    mode_tag = "dry_run" if req.dry_run else "hitl_gated_live"
    if not req.state_patch and model_used == orig_model and req.dry_run:
        forked_out = orig_out
    else:
        forked_out = f"[{mode_tag} fork step={req.step_index} model={model_used}{patch_note}]\n{orig_out}".strip()

    state_delta = {k: {"from": orig_state.get(k), "to": v} for k, v in (req.state_patch or {}).items() if orig_state.get(k) != v}
    if model_used != orig_model:
        state_delta["model"] = {"from": orig_model, "to": model_used}

    return TimeTravelDiffResult(
        trace_id=req.trace_id,
        fork_id=f"fork_{uuid4().hex[:10]}",
        step_index=req.step_index,
        dry_run=req.dry_run,
        original_model=orig_model,
        model_used=model_used,
        original_output=orig_out,
        forked_output=forked_out,
        tool_calls_added=added,
        tool_calls_removed=removed,
        token_delta=token_delta,
        score_delta=round(score_delta, 4),
        state_delta=state_delta,
        unified_diff=compute_unified_diff(orig_out, forked_out),
    )


def create_time_travel_router(store_getter: Callable[[], Any]) -> APIRouter:
    """Create FastAPI routes for trace checkpoint listing and fork-and-replay."""
    tt_router = APIRouter(tags=["audit-time-travel"])

    def _tenant(hdr: str | None, qry: str | None) -> str:
        return (hdr or qry or "default").strip() or "default"

    @tt_router.get("/audit/traces/{trace_id}/checkpoints")
    @tt_router.get("/api/v1/audit/traces/{trace_id}/checkpoints")
    async def list_trace_checkpoints(
        trace_id: str,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        resolved = _tenant(x_tenant_id, tenant_id)
        events, runs = await store_getter().get_trace_timeline(resolved, trace_id)
        if not events and not runs:
            raise HTTPException(status_code=404, detail=f"Trace '{trace_id}' not found")
        cps = extract_checkpoints(events, runs)
        return {"trace_id": trace_id, "tenant_id": resolved, "total_checkpoints": len(cps), "checkpoints": cps}

    @tt_router.post("/audit/traces/{trace_id}/fork", response_model=TimeTravelDiffResult)
    @tt_router.post("/api/v1/audit/traces/{trace_id}/fork", response_model=TimeTravelDiffResult)
    async def fork_trace(
        trace_id: str,
        body: dict[str, Any] = Body(default_factory=dict),
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
    ) -> TimeTravelDiffResult:
        resolved = _tenant(x_tenant_id, tenant_id)
        req = TimeTravelForkRequest.model_validate({**body, "trace_id": trace_id})
        try:
            return await fork_trace_replay(store_getter(), resolved, req)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return tt_router

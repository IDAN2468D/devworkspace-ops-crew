"""Phase 12 HTTP & SSE endpoints for APEV (Analyze -> Plan -> Execute -> Verify) runs."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field

from services.ops_agent_service.apev_orchestrator import (
    APEVOrchestrator,
    APEVPhaseResult,
    APEVPlanStep,
    APEVRunResult,
)
from services.ops_agent_service.apev_planners import (
    build_catalog_dag_planner,
    build_consensus_verifier,
)
from services.ops_agent_service.durable_runner import InMemoryDurableRunner
from services.ops_agent_service.mcp_client import MCP_SERVER_ORIGIN, mcp_request_context
from services.ops_agent_service.model_router import ModelRoutingExhaustedError
from services.ops_agent_service.routers.ops_run_helpers import (
    OpsRunWithSessionRequest,
    _extract_mcp_headers,
)
from services.ops_agent_service.streaming import format_sse_event
from services.ops_agent_service.telemetry import CircuitBreakerTripped
from services.ops_agent_service.tools import hitl_execution_scope
from shared.events import TOPIC_OPS_RUN_COMPLETED
from shared.schemas import PendingAction, SSEEvent

router = APIRouter()
_durable_runner = InMemoryDurableRunner()


class APEVRunRequest(OpsRunWithSessionRequest):
    workflow_id: str | None = Field(default=None, description="Optional durable workflow ID for idempotent replay")
    max_replans: int | None = Field(default=None, ge=0, le=5, description="Override max verify->replan retries")
    use_dag_planner: bool = Field(default=True, description="Use ServiceCatalog + domain_router dynamic DAG planner")
    use_consensus_verifier: bool = Field(default=False, description="Verify outputs with AdversarialConsensusEngine")


def _build_orchestrator(ops_main: Any, req: APEVRunRequest) -> APEVOrchestrator:
    return APEVOrchestrator(
        guardrails=ops_main.guardrails, context_manager=ops_main.context_manager,
        memory_store=ops_main.memory_store, durable_runner=_durable_runner,
        max_replans=ops_main.settings.apev_max_replans, min_confidence=ops_main.settings.apev_verify_min_confidence,
        default_planner=build_catalog_dag_planner() if req.use_dag_planner else None,
        default_verifier=build_consensus_verifier() if req.use_consensus_verifier else None,
    )


def _build_system_note(auto_approve: bool, mcp_origin: str) -> str:
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    parts = [f"[Current UTC time: {now_str} — use Asia/Jerusalem (+02:00) for Israeli calendar events.]"]
    if auto_approve:
        parts.append("[Auto-Execute enabled: low/medium write actions execute immediately; high-risk actions go to HITL.]")
    if mcp_origin.lower() == MCP_SERVER_ORIGIN:
        parts.append("[Request originated from mcp-server-service: recursive invoke_ops_crew calls are forbidden.]")
    return "\n".join(parts)


def _select_runner(ops_main: Any, source: str) -> Any:
    use_fast = (
        ops_main.settings.ops_fast_single_agent_for_telegram
        and source in ("telegram", "telegram_scheduler", "telegram_avatar")
        and ops_main.state.get("fast_agent") is not None
    )
    return ops_main.state["fast_agent"] if use_fast else ops_main.state["supervisor"]


def _make_executor(ops_main: Any, runner: Any, auto_approve: bool, source: str):
    note = f"Auto-executed via {source}" if auto_approve else None

    async def _execute(
        exec_prompt: str, _plan: list[APEVPlanStep], _attempt: int
    ) -> tuple[str, str, list[dict[str, Any]]]:
        with hitl_execution_scope(auto_approve=auto_approve, decision_note=note) as raw_executed:
            try:
                routed = await ops_main.model_router.execute(
                    lambda mid: ops_main._invoke_runner_with_model(runner, mid, exec_prompt)
                )
                out_text, model_used = routed.content, routed.model_used
            except ModelRoutingExhaustedError as exc:
                out_text, model_used = f"RESOURCE_EXHAUSTED: {exc}", ops_main.settings.gemini_model_id
        actions = [PendingAction.model_validate(item).model_dump(mode="json") for item in raw_executed]
        return out_text, model_used, actions

    return _execute


@router.post("/api/v1/ops/apev/run", response_model=APEVRunResult)
async def run_apev_workflow(req: APEVRunRequest, request: Request) -> APEVRunResult:
    from services.ops_agent_service import main as ops_main

    if not ops_main.settings.apev_enabled:
        raise HTTPException(status_code=503, detail="APEV orchestrator is disabled")

    t0 = time.perf_counter()
    mcp_origin, mcp_tenant, mcp_auth = _extract_mcp_headers(request)
    session_id = req.session_id or "default"
    runner = _select_runner(ops_main, req.source)
    orchestrator = _build_orchestrator(ops_main, req)

    with mcp_request_context(origin=mcp_origin, tenant_id=mcp_tenant, authorization=mcp_auth):
        result = await orchestrator.run(
            prompt=req.prompt,
            session_id=session_id,
            system_note=_build_system_note(req.auto_approve, mcp_origin),
            executor=_make_executor(ops_main, runner, req.auto_approve, req.source),
            workflow_id=req.workflow_id,
            max_replans=req.max_replans,
        )

    if result.blocked:
        ops_main.telemetry_tracker.record_guardrail_block("input", "apev_analyze")
        raise HTTPException(status_code=400, detail=result.final_output)

    ops_main.memory_store.append_turn(session_id, "user", result.prompt)
    ops_main.memory_store.append_turn(session_id, "assistant", result.final_output)
    try:
        tel = ops_main.telemetry_tracker.record_run(
            model_name=result.model_used or ops_main.settings.gemini_model_id,
            prompt_text=result.prompt,
            output_text=result.final_output,
            latency_seconds=time.perf_counter() - t0,
            steps=max(1, len(result.phases)),
        ).to_dict()
    except CircuitBreakerTripped as exc:
        ops_main.telemetry_tracker.record_guardrail_block("telemetry", "circuit_breaker")
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    await ops_main.event_bus.publish(
        topic=TOPIC_OPS_RUN_COMPLETED,
        event_type="ops.apev.completed",
        payload={
            "workflow_id": result.workflow_id, "session_id": session_id, "source": req.source,
            "verified": result.verified, "confidence": result.confidence, "replans_used": result.replans_used,
            "summary": result.final_output[:300], "telemetry": tel,
        },
    )
    return result


@router.post("/api/v1/ops/apev/stream")
async def stream_apev_workflow(req: APEVRunRequest, request: Request) -> StreamingResponse:
    from services.ops_agent_service import main as ops_main

    if not ops_main.settings.apev_enabled:
        raise HTTPException(status_code=503, detail="APEV orchestrator is disabled")

    mcp_origin, mcp_tenant, mcp_auth = _extract_mcp_headers(request)
    session_id = req.session_id or "default"
    runner = _select_runner(ops_main, req.source)
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    seq = 0

    def _frame(event_type: str, data: dict[str, Any]) -> str:
        nonlocal seq
        seq += 1
        return format_sse_event(SSEEvent(event=event_type, data=data, sequence=seq))

    async def _on_phase(phase_res: APEVPhaseResult) -> None:
        await queue.put(_frame(f"apev_{phase_res.phase}", phase_res.model_dump(mode="json")))

    async def _producer() -> None:
        orchestrator = _build_orchestrator(ops_main, req)
        try:
            with mcp_request_context(origin=mcp_origin, tenant_id=mcp_tenant, authorization=mcp_auth):
                res = await orchestrator.run(
                    prompt=req.prompt, session_id=session_id,
                    system_note=_build_system_note(req.auto_approve, mcp_origin),
                    executor=_make_executor(ops_main, runner, req.auto_approve, req.source),
                    workflow_id=req.workflow_id, max_replans=req.max_replans, on_phase=_on_phase,
                )
            await queue.put(_frame("final_answer", res.model_dump(mode="json")))
        except Exception as exc:
            await queue.put(_frame("error", {"detail": str(exc)}))
        finally:
            await queue.put(None)

    async def _stream():
        task = asyncio.create_task(_producer())
        try:
            while (item := await queue.get()) is not None:
                yield item
        finally:
            await task

    return StreamingResponse(
        _stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )

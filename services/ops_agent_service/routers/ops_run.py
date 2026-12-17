"""Core /api/v1/ops/run and /api/v1/ops/run/stream endpoints."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from agno.agent import Agent
from agno.team import Team
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from services.ops_agent_service.mcp_client import MCP_SERVER_ORIGIN, mcp_request_context
from services.ops_agent_service.model_router import (
    ModelRoutingExhaustedError,
    classify_inline_error_text,
)
from services.ops_agent_service.routers.ops_run_helpers import (  # noqa: F401
    OpsRunWithSessionRequest,
    _extract_mcp_headers,
    _invoke_runner_with_model,
    _is_rate_limit_error_text,
    _synthesize_executed_actions_summary,
)
from services.ops_agent_service.streaming import stream_ops_events
from services.ops_agent_service.telemetry import CircuitBreakerTripped
from services.ops_agent_service.tools import hitl_execution_scope
from shared.events import TOPIC_OPS_RUN_COMPLETED
from shared.schemas import OpsRunResponse, PendingAction

router = APIRouter()


def _use_fast_agent(ops_main: Any, source: str) -> bool:
    return (
        ops_main.settings.ops_fast_single_agent_for_telegram
        and source in ("telegram", "telegram_scheduler", "telegram_avatar")
        and ops_main.state.get("fast_agent") is not None
    )


def _resolve_runner(ops_main: Any, *, use_fast: bool, prompt: str) -> Any:
    base = ops_main.state.get("fast_agent") if use_fast else ops_main.state.get("supervisor")
    bundle = ops_main.state.get("mcp_bundle")
    if bundle is not None:
        try:
            if use_fast and ops_main.settings.fast_ops_dynamic_tool_filter and isinstance(base, Agent):
                return ops_main.build_fast_ops_agent(bundle, prompt=prompt)
            if not use_fast and isinstance(base, Team):
                return ops_main.build_ops_supervisor(bundle, prompt=prompt)
        except TypeError:
            pass
    return base


@router.post("/api/v1/ops/run", response_model=OpsRunResponse)
async def run_ops_crew(req: OpsRunWithSessionRequest, request: Request) -> OpsRunResponse:
    from services.ops_agent_service import main as ops_main

    t0 = time.perf_counter()
    mcp_origin, mcp_tenant, mcp_auth = _extract_mcp_headers(request)
    input_check = ops_main.guardrails.check_input(req.prompt)
    if not input_check.allowed:
        ops_main.telemetry_tracker.record_guardrail_block(input_check.stage, input_check.reason)
        raise HTTPException(status_code=400, detail=f"Blocked by Input Guardrail ({input_check.reason})")
    safe_prompt = input_check.sanitized_text or req.prompt

    session_id = req.session_id or "default"
    if not req.auto_approve:
        cached = ops_main.semantic_cache.get(safe_prompt, namespace=session_id)
        if cached.hit and cached.value is not None:
            pending = await ops_main._fetch_pending_actions()
            return OpsRunResponse(supervisor_output=cached.value, pending_actions=pending, executed_actions=[])

    context_block = ops_main.memory_store.build_context_block(session_id)
    sys_parts: list[str] = [
        f"[התאריך והשעה הנוכחיים (UTC): {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} — "
        "בעת קביעת אירועים ביומן בישראל השתמש באזור זמן +02:00 / Asia/Jerusalem.]"
    ]
    if req.auto_approve:
        sys_parts.append(
            "[מצב ביצוע אוטומטי (Auto-Execute) מופעל: פעולות כתיבה בסיכון נמוך/בינוני יבוצעו מיד בפועל, "
            "ופעולות בסיכון גבוה (כמו gmail_send או github_pr_review) יועברו אוטומטית לאישור בלחיצה (HITL). "
            "דווח למשתמש בצורה ברורה מה בוצע בפועל ומה ממתין לאישור.]"
        )
    if mcp_origin.lower() == MCP_SERVER_ORIGIN:
        sys_parts.append(
            "[בקשה זו הגיעה מתוך mcp-server-service (X-MCP-Origin: mcp-server-service): "
            "חל איסור לקרוא באופן רקורסיבי לכלי invoke_ops_crew.]"
        )
    enriched_prompt, _ = ops_main.context_manager.assemble(
        system_note="\n".join(sys_parts), memory_block=context_block, user_prompt=safe_prompt
    )
    use_fast = _use_fast_agent(ops_main, req.source)
    runner = _resolve_runner(ops_main, use_fast=use_fast, prompt=safe_prompt)
    note = f"Auto-executed via {req.source}" if req.auto_approve else None
    model_used, is_rate_limited, exhausted_reason = ops_main.settings.gemini_model_id, False, ""
    with (
        mcp_request_context(origin=mcp_origin, tenant_id=mcp_tenant, authorization=mcp_auth),
        hitl_execution_scope(auto_approve=req.auto_approve, decision_note=note) as raw_executed,
    ):
        try:
            routed = await ops_main.model_router.execute(
                lambda mid: ops_main._invoke_runner_with_model(runner, mid, enriched_prompt)
            )
            output_text, model_used = routed.content, routed.model_used
        except ModelRoutingExhaustedError as exc:
            is_rate_limited, exhausted_reason, output_text = True, str(exc), "RESOURCE_EXHAUSTED"

    executed_actions = [PendingAction.model_validate(item) for item in raw_executed]
    inline_err = classify_inline_error_text(output_text)
    if is_rate_limited or _is_rate_limit_error_text(output_text) or inline_err is not None:
        is_rate_limited = True
        if executed_actions:
            output_text = await ops_main._synthesize_executed_actions_summary(safe_prompt, executed_actions)
            is_rate_limited = False
        elif "http_5" in exhausted_reason or (inline_err and inline_err.startswith("http_5")):
            output_text = (
                "⏳ שרתי Gemini עמוסים זמנית כרגע (503 UNAVAILABLE) וגם מודל הגיבוי לא היה זמין. "
                "המתן מספר שניות ושלח שוב את ההודעה."
            )
        else:
            output_text = (
                "⏳ חרגת זמנית ממכסת הבקשות לדקה של Gemini Free Tier (15 בקשות בדקה למודל). "
                "המתן כ-30 שניות ושלח שוב את ההודעה."
            )

    output_check = ops_main.guardrails.check_output(output_text)
    if output_check.masked_entities:
        ops_main.telemetry_tracker.record_guardrail_block(output_check.stage, output_check.reason)
    output_text = output_check.sanitized_text or output_text

    if not is_rate_limited:
        ops_main.memory_store.append_turn(session_id, "user", safe_prompt)
        ops_main.memory_store.append_turn(session_id, "assistant", output_text)
        if not req.auto_approve and not executed_actions:
            ops_main.semantic_cache.set(safe_prompt, output_text, namespace=session_id)

    try:
        run_tel = ops_main.telemetry_tracker.record_run(
            model_name=model_used,
            prompt_text=enriched_prompt,
            output_text=output_text,
            latency_seconds=time.perf_counter() - t0,
            steps=max(1, len(executed_actions) + 1),
        )
        telemetry_dict = run_tel.to_dict()
    except CircuitBreakerTripped as exc:
        ops_main.telemetry_tracker.record_guardrail_block("telemetry", "circuit_breaker")
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    pending = await ops_main._fetch_pending_actions()
    await ops_main.event_bus.publish(
        topic=TOPIC_OPS_RUN_COMPLETED, event_type="ops.run.completed",
        payload={
            "session_id": session_id, "source": req.source, "prompt": safe_prompt,
            "summary": output_text[:300], "pending_actions_count": len(pending),
            "executed_actions_count": len(executed_actions), "model_used": model_used,
            "telemetry": telemetry_dict,
        },
    )
    return OpsRunResponse(supervisor_output=output_text, pending_actions=pending, executed_actions=executed_actions)


@router.post("/api/v1/ops/run/stream")
async def run_ops_crew_stream(req: OpsRunWithSessionRequest, request: Request) -> StreamingResponse:
    from services.ops_agent_service import main as ops_main

    mcp_origin, mcp_tenant, mcp_auth = _extract_mcp_headers(request)
    session_id = req.session_id or "default"
    use_fast = _use_fast_agent(ops_main, req.source)
    runner = _resolve_runner(ops_main, use_fast=use_fast, prompt=req.prompt)

    async def _publish(payload: dict[str, Any]) -> None:
        await ops_main.event_bus.publish(
            topic=TOPIC_OPS_RUN_COMPLETED, event_type="ops.run.completed", payload=payload
        )

    event_stream = stream_ops_events(
        prompt=req.prompt, session_id=session_id, source=req.source, auto_approve=req.auto_approve,
        agent_name="FastOpsAgent" if use_fast else "OpsSupervisor",
        invoke_model=lambda mid, text: ops_main._invoke_runner_with_model(runner, mid, text),
        guardrails=ops_main.guardrails, context_manager=ops_main.context_manager,
        memory_store=ops_main.memory_store, telemetry_tracker=ops_main.telemetry_tracker,
        semantic_cache=ops_main.semantic_cache, model_router=ops_main.model_router,
        fetch_pending_actions=ops_main._fetch_pending_actions, publish_completed=_publish,
        default_model_id=ops_main.settings.gemini_model_id,
    )

    async def _scoped_stream():
        with mcp_request_context(origin=mcp_origin, tenant_id=mcp_tenant, authorization=mcp_auth):
            async for chunk in event_stream:
                yield chunk

    return StreamingResponse(
        _scoped_stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )

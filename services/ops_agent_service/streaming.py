import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from services.ops_agent_service.context_manager import ContextManager
from services.ops_agent_service.guardrails import AgentGuardrails
from services.ops_agent_service.memory import ConversationMemoryStore
from services.ops_agent_service.model_router import ModelRouter, ModelRoutingExhaustedError
from services.ops_agent_service.semantic_cache import SemanticCache
from services.ops_agent_service.telemetry import AgentTelemetryTracker, CircuitBreakerTripped
from services.ops_agent_service.tools import hitl_execution_scope
from shared.schemas import CacheMetadata, PendingAction, SSEEvent


def format_sse_event(event: SSEEvent) -> str:
    """Serialize an SSEEvent into a standard text/event-stream frame."""
    return f"event: {event.event}\ndata: {event.model_dump_json()}\n\n"


def _build_system_note(auto_approve: bool) -> str:
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    parts = [
        f"[התאריך והשעה הנוכחיים (UTC): {now_str} — "
        "בעת קביעת אירועים ביומן בישראל השתמש באזור זמן +02:00 / Asia/Jerusalem.]"
    ]
    if auto_approve:
        parts.append(
            "[מצב ביצוע אוטומטי מלא (Auto-Execute) מופעל: כל כלי כתיבה שתפעיל יבוצע מיד בפועל "
            "ללא המתנה לאישור אנושי. דווח למשתמש בצורה ברורה אילו פעולות בוצעו בפועל.]"
        )
    return "\n".join(parts)


async def stream_ops_events(
    *,
    prompt: str,
    session_id: str,
    source: str,
    auto_approve: bool,
    agent_name: str,
    invoke_model: Callable[[str, str], Awaitable[Any]],
    guardrails: AgentGuardrails,
    context_manager: ContextManager,
    memory_store: ConversationMemoryStore,
    telemetry_tracker: AgentTelemetryTracker,
    semantic_cache: SemanticCache,
    model_router: ModelRouter,
    fetch_pending_actions: Callable[[], Awaitable[list[PendingAction]]],
    publish_completed: Callable[[dict[str, Any]], Awaitable[None]],
    default_model_id: str,
) -> AsyncIterator[str]:
    """Yield SSE frames: guardrail_check, agent_selected, tool_call, hitl_enqueued, final_answer."""
    t0, seq = time.perf_counter(), 0

    def _emit(event_type: str, data: dict[str, Any]) -> str:
        nonlocal seq
        seq += 1
        return format_sse_event(SSEEvent(event=event_type, data=data, sequence=seq))

    in_chk = guardrails.check_input(prompt)
    yield _emit(
        "guardrail_check",
        {"stage": in_chk.stage, "allowed": in_chk.allowed, "reason": in_chk.reason, "masked_entities": in_chk.masked_entities},
    )
    if not in_chk.allowed:
        telemetry_tracker.record_guardrail_block(in_chk.stage, in_chk.reason)
        yield _emit(
            "final_answer",
            {
                "blocked": True,
                "supervisor_output": f"Blocked by Input Guardrail ({in_chk.reason})",
                "pending_actions": [],
                "executed_actions": [],
                "cache_metadata": CacheMetadata(backend=semantic_cache.backend).model_dump(),
            },
        )
        return

    safe_prompt = in_chk.sanitized_text or prompt
    cached = semantic_cache.get(safe_prompt, namespace=session_id) if not auto_approve else None
    cache_hit = bool(cached and cached.hit and cached.value is not None)
    yield _emit(
        "agent_selected",
        {"agent_name": agent_name, "session_id": session_id, "source": source, "auto_approve": auto_approve, "cache_hit": cache_hit},
    )

    if cache_hit and cached is not None and cached.value is not None:
        pending = await fetch_pending_actions()
        yield _emit(
            "final_answer",
            {
                "supervisor_output": cached.value,
                "model_used": "semantic_cache",
                "pending_actions": [p.model_dump(mode="json") for p in pending],
                "executed_actions": [],
                "cache_metadata": cached.metadata.model_dump(),
            },
        )
        return

    enriched_prompt, _ = context_manager.assemble(
        system_note=_build_system_note(auto_approve),
        memory_block=memory_store.build_context_block(session_id),
        user_prompt=safe_prompt,
    )
    note = f"Auto-executed via {source}" if auto_approve else None
    is_rate_limited, model_used = False, default_model_id
    with hitl_execution_scope(auto_approve=auto_approve, decision_note=note) as raw_executed:
        try:
            routed = await model_router.execute(lambda m_id: invoke_model(m_id, enriched_prompt))
            output_text, model_used = routed.content, routed.model_used
        except ModelRoutingExhaustedError as exc:
            is_rate_limited = True
            if "http_5" in str(exc):
                output_text = "⏳ שרתי Gemini עמוסים זמנית כרגע (503 UNAVAILABLE). המתן מספר שניות ושלח שוב."
            else:
                output_text = "⏳ חרגת זמנית ממכסת הבקשות לדקה של Gemini Free Tier. המתן כ-30 שניות ושלח שוב."

    executed_actions = [PendingAction.model_validate(item) for item in raw_executed]
    if executed_actions:
        for act in executed_actions:
            yield _emit(
                "tool_call",
                {"tool_name": act.action_type, "action_id": act.action_id, "summary": act.summary, "model_used": model_used, "status": str(act.status)},
            )
    else:
        yield _emit(
            "tool_call",
            {"tool_name": "ops_agent_arun", "model_used": model_used, "status": "rate_limited" if is_rate_limited else "completed"},
        )

    pending = await fetch_pending_actions()
    if pending:
        yield _emit(
            "hitl_enqueued",
            {"count": len(pending), "action_ids": [p.action_id for p in pending], "actions": [p.model_dump(mode="json") for p in pending]},
        )

    out_chk = guardrails.check_output(output_text)
    if out_chk.masked_entities:
        telemetry_tracker.record_guardrail_block(out_chk.stage, out_chk.reason)
    output_text = out_chk.sanitized_text or output_text
    yield _emit(
        "guardrail_check",
        {"stage": out_chk.stage, "allowed": out_chk.allowed, "reason": out_chk.reason, "masked_entities": out_chk.masked_entities},
    )

    cache_meta = CacheMetadata(cache_hit=False, backend=semantic_cache.backend)
    if not is_rate_limited:
        memory_store.append_turn(session_id, "user", safe_prompt)
        memory_store.append_turn(session_id, "assistant", output_text)
        if not auto_approve and not executed_actions:
            cache_meta = semantic_cache.set(safe_prompt, output_text, namespace=session_id)

    try:
        run_tel = telemetry_tracker.record_run(
            model_name=model_used,
            prompt_text=enriched_prompt,
            output_text=output_text,
            latency_seconds=time.perf_counter() - t0,
            steps=max(1, len(executed_actions) + 1),
        )
        telemetry_dict: dict[str, Any] = run_tel.to_dict()
    except CircuitBreakerTripped as exc:
        telemetry_tracker.record_guardrail_block("telemetry", "circuit_breaker")
        telemetry_dict = {"circuit_breaker_tripped": str(exc)}

    await publish_completed(
        {
            "session_id": session_id,
            "source": source,
            "prompt": safe_prompt,
            "summary": output_text[:300],
            "pending_actions_count": len(pending),
            "executed_actions_count": len(executed_actions),
            "model_used": model_used,
            "telemetry": telemetry_dict,
        }
    )
    yield _emit(
        "final_answer",
        {
            "supervisor_output": output_text,
            "model_used": model_used,
            "pending_actions": [p.model_dump(mode="json") for p in pending],
            "executed_actions": [a.model_dump(mode="json") for a in executed_actions],
            "cache_metadata": cache_meta.model_dump(),
            "telemetry": telemetry_dict,
        },
    )

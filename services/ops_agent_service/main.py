import logging
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from services.ops_agent_service.agents import (
    _resolve_agent_model_ids,
    build_fast_ops_agent,
    build_ops_supervisor,
)
from services.ops_agent_service.agents_sre import IncidentSREAgent
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.context_manager import ContextManager
from services.ops_agent_service.guardrails import AgentGuardrails
from services.ops_agent_service.knowledge_graph import knowledge_graph
from services.ops_agent_service.learned_memory import learned_memory_store
from services.ops_agent_service.mcp_client import (
    MCP_CALLER_HEADER,
    MCP_ORIGIN_HEADER,
    MCP_SERVER_ORIGIN,
    OPS_AGENT_CALLER,
    is_mcp_recursion_origin,
    mcp_request_context,
)
from services.ops_agent_service.mcp_connectors import build_mcp_bundle
from services.ops_agent_service.memory import ConversationMemoryStore
from services.ops_agent_service.model_router import (
    ModelRouter,
    ModelRoutingExhaustedError,
    is_rate_limit_text,
)
from services.ops_agent_service.semantic_cache import SemanticCache
from services.ops_agent_service.streaming import stream_ops_events
from services.ops_agent_service.telemetry import AgentTelemetryTracker, CircuitBreakerTripped
from services.ops_agent_service.tools import hitl_execution_scope
from shared.errors import register_error_handlers
from shared.events import (
    TOPIC_HITL_ACTION_DECIDED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SRE_INCIDENT_DIAGNOSED,
    KafkaEventBus,
)
from shared.observability import register_observability
from shared.schemas import DomainEvent, OpsRunRequest, OpsRunResponse, PendingAction
from shared.schemas_phase7 import (
    AlertmanagerWebhookPayload,
    GraphNeighborsResponse,
    IncidentDiagnosis,
    LearningDomain,
)
from shared.tracing import init_tracing

logger = logging.getLogger(__name__)

settings = get_ops_settings()
state: dict[str, Any] = {}
memory_store = ConversationMemoryStore(
    redis_url=settings.redis_url,
    enabled=settings.redis_enabled,
)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


class OpsRunWithSessionRequest(OpsRunRequest):
    session_id: str = Field(default="default", description="מזהה שיחה לזיכרון מתמשך")


class FeedbackRequest(BaseModel):
    action_type: str = Field(default="general", description="סוג הפעולה שעליה ניתן הפידבק")
    status: str = Field(default="feedback", description="סטטוס (approved / rejected / feedback)")
    summary: str = Field(default="", description="תיאור קצר של הפעולה או ההעדפה")
    note: str = Field(default="", description="הערת העדפה מהמשתמש")


async def handle_hitl_decision_event(_topic: str, event: DomainEvent) -> None:
    """Learn user preferences from HITL approval/rejection Kafka events."""
    payload = event.payload
    action_type = str(payload.get("action_type", "unknown"))
    status = str(payload.get("status", "unknown"))
    summary = str(payload.get("summary", ""))
    note = payload.get("decision_note") or payload.get("note") or ""
    memory_store.record_hitl_decision(
        action_type=action_type,
        status=status,
        summary=summary,
        note=str(note),
    )
    if action_type == "save_learning" and status.lower() == "approved":
        nested_payload = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
        insight_data = nested_payload.get("insight") if isinstance(nested_payload, dict) else None
        if insight_data:
            approver = str(payload.get("decided_by") or payload.get("approved_by") or "hitl_approver")
            learned_memory_store.commit_approved_learning(
                insight_data,
                approved_by=approver,
                action_id=payload.get("action_id"),
            )


async def _fetch_pending_actions() -> list[PendingAction]:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{settings.hitl_service_url}/api/v1/hitl/pending")
            resp.raise_for_status()
            return [PendingAction.model_validate(item) for item in resp.json()]
    except Exception:
        return []


@asynccontextmanager
async def lifespan(_: FastAPI):
    mcp_bundle = build_mcp_bundle()
    await mcp_bundle.connect()
    state["mcp_bundle"] = mcp_bundle
    state["supervisor"] = build_ops_supervisor(mcp_bundle)
    state["fast_agent"] = build_fast_ops_agent(mcp_bundle)
    await event_bus.start_producer()
    await event_bus.start_consumer(
        topics=[TOPIC_HITL_ACTION_DECIDED],
        group_id="ops-agent-learning-group",
        handler=handle_hitl_decision_event,
    )
    try:
        yield
    finally:
        await event_bus.stop()
        await mcp_bundle.close()


app = FastAPI(
    title="DevWorkspace Ops Agent Service",
    version="2.0.0",
    description="Multi-Agent Crew (Agno + Gemini + Read-Only MCP) Microservice",
    lifespan=lifespan,
)
metrics_registry = register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)
guardrails = AgentGuardrails()
context_manager = ContextManager()
telemetry_tracker = AgentTelemetryTracker(
    service_name=settings.service_name,
    registry=metrics_registry,
)
semantic_cache = SemanticCache(
    redis_url=settings.redis_url,
    enabled=settings.redis_enabled,
    service_name=settings.service_name,
    registry=metrics_registry,
)
model_router = ModelRouter(
    models=[settings.gemini_model_id, "gemini-2.5-flash", "gemini-2.0-flash"],
    service_name=settings.service_name,
    registry=metrics_registry,
)


def _is_rate_limit_error_text(text: str) -> bool:
    """Detect Gemini 429 RESOURCE_EXHAUSTED JSON payloads returned inline by Agno."""
    return is_rate_limit_text(text)


async def _invoke_runner_with_model(runner: Any, model_id: str, prompt: str) -> Any:
    model_obj = getattr(runner, "model", None)
    if model_obj is not None and hasattr(model_obj, "id"):
        model_obj.id = model_id
    return await runner.arun(prompt)


async def _synthesize_executed_actions_summary(
    prompt: str,
    executed_actions: list[PendingAction],
) -> str:
    """Produce a clean Hebrew summary when sub-agents succeeded but coordinator synthesis hit 429."""
    bullet_lines = [f"- [{a.action_type}] {a.summary}" for a in executed_actions]
    deterministic = "המשימה בוצעה בהצלחה! הפעולות הבאות הושלמו אוטומטית:\n" + "\n".join(bullet_lines)

    if not settings.google_api_key:
        return deterministic

    synth_prompt = (
        f"בקשת המשתמש: {prompt}\n"
        f"הפעולות שבוצעו בפועל על ידי הסוכנים:\n" + "\n".join(bullet_lines) + "\n\n"
        "כתוב תשובה קצרה, טבעית וברורה בעברית המסכמת למשתמש שהבקשה טופלה ומה בוצע."
    )
    candidate_models = [settings.gemini_model_id or "gemini-3.5-flash-lite"]
    async with httpx.AsyncClient(timeout=15.0) as client:
        for model_id in candidate_models:
            try:
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent",
                    params={"key": settings.google_api_key},
                    json={"contents": [{"parts": [{"text": synth_prompt}]}]},
                )
                if resp.status_code == 200:
                    candidates = resp.json().get("candidates") or []
                    if candidates:
                        parts = (candidates[0].get("content") or {}).get("parts") or []
                        text = "".join(str(p.get("text", "")) for p in parts).strip()
                        if text:
                            return text
            except Exception as exc:
                logger.debug("Fallback synthesis on %s failed: %s", model_id, exc)
    return deterministic


@app.get("/health")
def health() -> dict[str, Any]:
    supervisor_model_id, worker_models = _resolve_agent_model_ids()
    return {
        "service": settings.service_name,
        "status": "ok",
        "use_real_mcp": settings.use_real_mcp,
        "kafka_enabled": settings.kafka_enabled,
        "redis_enabled": settings.redis_enabled,
        "memory_backend": memory_store.backend,
        "supervisor_model": supervisor_model_id,
        "worker_models": worker_models,
        "fast_single_agent_for_telegram": settings.ops_fast_single_agent_for_telegram,
    }


def _extract_mcp_headers(request: Request) -> tuple[str, str, str]:
    """Extract MCP origin/tenant/auth headers and reject recursive invoke_ops_crew hops."""
    origin = request.headers.get(MCP_ORIGIN_HEADER, "").strip()
    caller = request.headers.get(MCP_CALLER_HEADER, "").strip().lower()
    if origin.lower() == MCP_SERVER_ORIGIN and (
        caller == OPS_AGENT_CALLER or is_mcp_recursion_origin()
    ):
        raise HTTPException(
            status_code=409,
            detail="Recursive invoke_ops_crew call blocked (X-MCP-Origin: mcp-server-service)",
        )
    tenant_id = request.headers.get("x-tenant-id", "").strip()
    authorization = request.headers.get("authorization", "").strip()
    return origin, tenant_id, authorization


@app.post("/api/v1/ops/run", response_model=OpsRunResponse)
async def run_ops_crew(req: OpsRunWithSessionRequest, request: Request) -> OpsRunResponse:
    t0 = time.perf_counter()
    mcp_origin, mcp_tenant, mcp_auth = _extract_mcp_headers(request)
    input_check = guardrails.check_input(req.prompt)
    if not input_check.allowed:
        telemetry_tracker.record_guardrail_block(input_check.stage, input_check.reason)
        raise HTTPException(
            status_code=400,
            detail=f"Blocked by Input Guardrail ({input_check.reason})",
        )
    safe_prompt = input_check.sanitized_text or req.prompt

    session_id = req.session_id or "default"
    if not req.auto_approve:
        cached = semantic_cache.get(safe_prompt, namespace=session_id)
        if cached.hit and cached.value is not None:
            pending = await _fetch_pending_actions()
            return OpsRunResponse(
                supervisor_output=cached.value,
                pending_actions=pending,
                executed_actions=[],
            )

    context_block = memory_store.build_context_block(session_id)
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
    enriched_prompt, _ctx_report = context_manager.assemble(
        system_note="\n".join(sys_parts),
        memory_block=context_block,
        user_prompt=safe_prompt,
    )

    use_fast_agent = (
        settings.ops_fast_single_agent_for_telegram
        and req.source in ("telegram", "telegram_scheduler")
        and state.get("fast_agent") is not None
    )
    runner = state["fast_agent"] if use_fast_agent else state["supervisor"]
    note = f"Auto-executed via {req.source}" if req.auto_approve else None
    model_used = settings.gemini_model_id
    is_rate_limited = False
    with (
        mcp_request_context(origin=mcp_origin, tenant_id=mcp_tenant, authorization=mcp_auth),
        hitl_execution_scope(auto_approve=req.auto_approve, decision_note=note) as raw_executed,
    ):
        try:
            routed = await model_router.execute(
                lambda model_id: _invoke_runner_with_model(runner, model_id, enriched_prompt)
            )
            output_text = routed.content
            model_used = routed.model_used
        except ModelRoutingExhaustedError:
            is_rate_limited = True
            output_text = "RESOURCE_EXHAUSTED"

    executed_actions = [PendingAction.model_validate(item) for item in raw_executed]

    if is_rate_limited or _is_rate_limit_error_text(output_text):
        is_rate_limited = True
        if executed_actions:
            output_text = await _synthesize_executed_actions_summary(safe_prompt, executed_actions)
            is_rate_limited = False
        else:
            output_text = (
                "⏳ חרגת זמנית ממכסת הבקשות לדקה של Gemini Free Tier (15 בקשות בדקה למודל). "
                "המתן כ-30 שניות ושלח שוב את ההודעה."
            )

    output_check = guardrails.check_output(output_text)
    if output_check.masked_entities:
        telemetry_tracker.record_guardrail_block(output_check.stage, output_check.reason)
    output_text = output_check.sanitized_text or output_text

    if not is_rate_limited:
        memory_store.append_turn(session_id, "user", safe_prompt)
        memory_store.append_turn(session_id, "assistant", output_text)
        if not req.auto_approve and not executed_actions:
            semantic_cache.set(safe_prompt, output_text, namespace=session_id)

    try:
        run_tel = telemetry_tracker.record_run(
            model_name=model_used,
            prompt_text=enriched_prompt,
            output_text=output_text,
            latency_seconds=time.perf_counter() - t0,
            steps=max(1, len(executed_actions) + 1),
        )
        telemetry_dict = run_tel.to_dict()
    except CircuitBreakerTripped as exc:
        telemetry_tracker.record_guardrail_block("telemetry", "circuit_breaker")
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    pending = await _fetch_pending_actions()

    await event_bus.publish(
        topic=TOPIC_OPS_RUN_COMPLETED,
        event_type="ops.run.completed",
        payload={
            "session_id": session_id,
            "source": req.source,
            "prompt": safe_prompt,
            "summary": output_text[:300],
            "pending_actions_count": len(pending),
            "executed_actions_count": len(executed_actions),
            "model_used": model_used,
            "telemetry": telemetry_dict,
        },
    )
    return OpsRunResponse(
        supervisor_output=output_text,
        pending_actions=pending,
        executed_actions=executed_actions,
    )


@app.post("/api/v1/ops/run/stream")
async def run_ops_crew_stream(req: OpsRunWithSessionRequest, request: Request) -> StreamingResponse:
    mcp_origin, mcp_tenant, mcp_auth = _extract_mcp_headers(request)
    session_id = req.session_id or "default"
    use_fast_agent = (
        settings.ops_fast_single_agent_for_telegram
        and req.source in ("telegram", "telegram_scheduler")
        and state.get("fast_agent") is not None
    )
    agent_name = "FastOpsAgent" if use_fast_agent else "OpsSupervisor"
    runner = state["fast_agent"] if use_fast_agent else state["supervisor"]

    async def _publish(payload: dict[str, Any]) -> None:
        await event_bus.publish(
            topic=TOPIC_OPS_RUN_COMPLETED,
            event_type="ops.run.completed",
            payload=payload,
        )

    event_stream = stream_ops_events(
        prompt=req.prompt,
        session_id=session_id,
        source=req.source,
        auto_approve=req.auto_approve,
        agent_name=agent_name,
        invoke_model=lambda model_id, prompt_text: _invoke_runner_with_model(
            runner, model_id, prompt_text
        ),
        guardrails=guardrails,
        context_manager=context_manager,
        memory_store=memory_store,
        telemetry_tracker=telemetry_tracker,
        semantic_cache=semantic_cache,
        model_router=model_router,
        fetch_pending_actions=_fetch_pending_actions,
        publish_completed=_publish,
        default_model_id=settings.gemini_model_id,
    )
    async def _scoped_stream():
        with mcp_request_context(origin=mcp_origin, tenant_id=mcp_tenant, authorization=mcp_auth):
            async for chunk in event_stream:
                yield chunk

    return StreamingResponse(
        _scoped_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/v1/ops/sessions/{session_id}")
def get_session_history(
    session_id: str,
    limit: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    turns = memory_store.get_history(session_id, limit=limit)
    return {"session_id": session_id, "turns": turns}


@app.delete("/api/v1/ops/sessions/{session_id}")
def delete_session_history(session_id: str) -> dict[str, Any]:
    existed = memory_store.clear_session(session_id)
    return {"session_id": session_id, "cleared": True, "existed": existed}


@app.get("/api/v1/ops/preferences")
def get_learned_preferences(
    limit: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    preferences = memory_store.get_preferences(limit=limit)
    return {"preferences": preferences}


@app.post("/api/v1/ops/feedback")
def record_manual_feedback(req: FeedbackRequest) -> dict[str, Any]:
    entry = memory_store.record_hitl_decision(
        action_type=req.action_type,
        status=req.status,
        summary=req.summary,
        note=req.note,
    )
    return {"recorded": True, "preference": entry}


@app.get("/api/v1/ops/learnings")
def get_approved_learnings(
    request: Request,
    domain: LearningDomain | None = Query(default=None),
    tenant_id: str | None = Query(default=None),
    q: str = Query(default=""),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    resolved_tenant = (tenant_id or request.headers.get("x-tenant-id") or "default").strip() or "default"
    items = (
        learned_memory_store.search_learnings(q, domain=domain, tenant_id=resolved_tenant, top_k=limit)
        if q.strip()
        else learned_memory_store.list_learnings(domain=domain, tenant_id=resolved_tenant, limit=limit)
    )
    return {
        "tenant_id": resolved_tenant,
        "domain": domain,
        "backend": learned_memory_store.backend,
        "learnings": [item.model_dump(mode="json") for item in items],
    }


@app.get("/api/v1/ops/graph/neighbors", response_model=GraphNeighborsResponse)
def get_graph_neighbors(
    entity: str = Query(..., min_length=1),
    as_of: datetime | None = Query(default=None),
) -> GraphNeighborsResponse:
    return knowledge_graph.get_neighbors(entity, as_of=as_of)


@app.post("/api/v1/ops/sre/investigate", response_model=IncidentDiagnosis)
async def investigate_sre_incident(
    payload: AlertmanagerWebhookPayload,
    request: Request,
    queue_hitl: bool = Query(default=True),
) -> IncidentDiagnosis:
    tenant_id = (request.headers.get("x-tenant-id") or "default").strip() or "default"
    diagnosis = IncidentSREAgent(memory_store=learned_memory_store).investigate(
        payload,
        tenant_id=tenant_id,
        queue_hitl=queue_hitl,
    )
    await event_bus.publish(
        topic=TOPIC_SRE_INCIDENT_DIAGNOSED,
        event_type=TOPIC_SRE_INCIDENT_DIAGNOSED,
        payload=diagnosis.model_dump(mode="json"),
    )
    return diagnosis


@app.post("/api/v1/ops/canva/execute")
async def execute_canva_hitl_action(body: dict[str, Any]) -> dict[str, Any]:
    from services.ops_agent_service.tools.canva import execute_canva_write_live

    op = str(body.get("operation") or "").strip().lower()
    payload = dict(body.get("payload") or {})
    if op not in ("create", "export"):
        raise HTTPException(status_code=400, detail=f"Unsupported Canva operation: {op}")
    return await execute_canva_write_live(op, payload)


@app.post("/api/v1/mcp/google/reconnect")
async def reconnect_google_mcp() -> dict[str, Any]:
    old_bundle = state.get("mcp_bundle")
    if old_bundle:
        await old_bundle.close()
    new_bundle = build_mcp_bundle()
    await new_bundle.connect()
    state["mcp_bundle"] = new_bundle
    state["supervisor"] = build_ops_supervisor(new_bundle)
    state["fast_agent"] = build_fast_ops_agent(new_bundle)
    return {"reconnected": True, "use_real_mcp": settings.use_real_mcp}

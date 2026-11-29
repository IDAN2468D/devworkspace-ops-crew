from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Query
from pydantic import BaseModel, Field

from services.ops_agent_service.agents import build_ops_supervisor
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import build_mcp_bundle
from services.ops_agent_service.memory import ConversationMemoryStore
from shared.errors import register_error_handlers
from shared.events import (
    TOPIC_HITL_ACTION_DECIDED,
    TOPIC_OPS_RUN_COMPLETED,
    KafkaEventBus,
)
from shared.observability import register_observability
from shared.schemas import DomainEvent, OpsRunRequest, OpsRunResponse, PendingAction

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
register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "use_real_mcp": settings.use_real_mcp,
        "kafka_enabled": settings.kafka_enabled,
        "redis_enabled": settings.redis_enabled,
        "memory_backend": memory_store.backend,
    }


@app.post("/api/v1/ops/run", response_model=OpsRunResponse)
async def run_ops_crew(req: OpsRunWithSessionRequest) -> OpsRunResponse:
    session_id = req.session_id or "default"
    context_block = memory_store.build_context_block(session_id)
    enriched_prompt = f"{context_block}\n\n{req.prompt}" if context_block else req.prompt

    supervisor = state["supervisor"]
    result = await supervisor.arun(enriched_prompt)
    output_text = str(result.content)

    memory_store.append_turn(session_id, "user", req.prompt)
    memory_store.append_turn(session_id, "assistant", output_text)

    pending = await _fetch_pending_actions()

    await event_bus.publish(
        topic=TOPIC_OPS_RUN_COMPLETED,
        event_type="ops.run.completed",
        payload={
            "session_id": session_id,
            "prompt": req.prompt,
            "summary": output_text[:300],
            "pending_actions_count": len(pending),
        },
    )
    return OpsRunResponse(supervisor_output=output_text, pending_actions=pending)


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


@app.post("/api/v1/mcp/google/reconnect")
async def reconnect_google_mcp() -> dict[str, Any]:
    old_bundle = state.get("mcp_bundle")
    if old_bundle:
        await old_bundle.close()
    new_bundle = build_mcp_bundle()
    await new_bundle.connect()
    state["mcp_bundle"] = new_bundle
    state["supervisor"] = build_ops_supervisor(new_bundle)
    return {"reconnected": True, "use_real_mcp": settings.use_real_mcp}

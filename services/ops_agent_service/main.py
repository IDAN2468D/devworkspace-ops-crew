import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI

from services.ops_agent_service.agents import (
    _resolve_agent_model_ids,
    build_fast_ops_agent,
    build_ops_supervisor,
)
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.context_manager import ContextManager
from services.ops_agent_service.guardrails import AgentGuardrails
from services.ops_agent_service.knowledge_graph import knowledge_graph  # noqa: F401
from services.ops_agent_service.learned_memory import learned_memory_store
from services.ops_agent_service.mcp_connectors import build_mcp_bundle
from services.ops_agent_service.memory import ConversationMemoryStore
from services.ops_agent_service.model_router import ModelRouter
from services.ops_agent_service.routers.ops_apev import router as apev_router
from services.ops_agent_service.routers.ops_catalog import router as catalog_router
from services.ops_agent_service.routers.ops_google_read import router as google_read_router
from services.ops_agent_service.routers.ops_graph import FeedbackRequest
from services.ops_agent_service.routers.ops_graph import router as graph_router
from services.ops_agent_service.routers.ops_run import (
    OpsRunWithSessionRequest,
    _extract_mcp_headers,
    _invoke_runner_with_model,
    _is_rate_limit_error_text,
)
from services.ops_agent_service.routers.ops_run import (
    _synthesize_executed_actions_summary as _base_synthesize,
)
from services.ops_agent_service.routers.ops_run import (
    router as run_router,
)
from services.ops_agent_service.semantic_cache import SemanticCache
from services.ops_agent_service.telemetry import AgentTelemetryTracker
from shared.errors import register_error_handlers
from shared.events import TOPIC_HITL_ACTION_DECIDED, KafkaEventBus
from shared.observability import register_observability
from shared.schemas import DomainEvent, PendingAction
from shared.tracing import init_tracing

__all__ = [
    "FeedbackRequest",
    "OpsRunWithSessionRequest",
    "_extract_mcp_headers",
    "_invoke_runner_with_model",
    "_is_rate_limit_error_text",
    "_synthesize_executed_actions_summary",
    "app",
    "event_bus",
    "handle_hitl_decision_event",
    "memory_store",
    "settings",
    "state",
]

logger = logging.getLogger(__name__)
settings = get_ops_settings()
state: dict[str, Any] = {}
memory_store = ConversationMemoryStore(redis_url=settings.redis_url, enabled=settings.redis_enabled)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


async def handle_hitl_decision_event(_topic: str, event: DomainEvent) -> None:
    """Learn user preferences from HITL approval/rejection Kafka events."""
    payload = event.payload
    action_type = str(payload.get("action_type", "unknown"))
    status = str(payload.get("status", "unknown"))
    memory_store.record_hitl_decision(
        action_type=action_type,
        status=status,
        summary=str(payload.get("summary", "")),
        note=str(payload.get("decision_note") or payload.get("note") or ""),
    )
    if action_type == "save_learning" and status.lower() == "approved":
        nested = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
        insight_data = nested.get("insight") if isinstance(nested, dict) else None
        if insight_data:
            approver = str(payload.get("decided_by") or payload.get("approved_by") or "hitl_approver")
            learned_memory_store.commit_approved_learning(
                insight_data, approved_by=approver, action_id=payload.get("action_id")
            )


async def _fetch_pending_actions() -> list[PendingAction]:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{settings.hitl_service_url}/api/v1/hitl/pending")
            resp.raise_for_status()
            return [PendingAction.model_validate(item) for item in resp.json()]
    except Exception:
        return []


async def _synthesize_executed_actions_summary(
    prompt: str, executed_actions: list[PendingAction]
) -> str:
    return await _base_synthesize(
        prompt,
        executed_actions,
        google_api_key=settings.google_api_key,
        gemini_model_id=settings.gemini_model_id,
    )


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
telemetry_tracker = AgentTelemetryTracker(service_name=settings.service_name, registry=metrics_registry)
semantic_cache = SemanticCache(
    redis_url=settings.redis_url,
    enabled=settings.redis_enabled,
    service_name=settings.service_name,
    registry=metrics_registry,
)
model_router = ModelRouter(
    models=[settings.gemini_model_id, "gemini-3.5-flash-lite", "gemini-3.5-flash"],
    service_name=settings.service_name,
    registry=metrics_registry,
)

app.include_router(run_router)
app.include_router(apev_router)
app.include_router(graph_router)
app.include_router(catalog_router)
app.include_router(google_read_router)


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
        "apev_enabled": settings.apev_enabled,
    }

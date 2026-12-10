from contextlib import asynccontextmanager

from fastapi import FastAPI

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.db import get_hitl_session, init_hitl_db
from services.hitl_service.handlers import WRITE_HANDLERS
from services.hitl_service.policy_engine import policy_engine
from services.hitl_service.routers.actions import (
    decide_action,
    edit_pending_action,
    enqueue_action,
    get_action,
    health,
    list_pending_actions,
    undo_action,
)
from services.hitl_service.routers.actions import (
    router as actions_router,
)
from services.hitl_service.routers.batch_actions import (
    router as batch_actions_router,
)
from services.hitl_service.routers.helpers import (
    METRIC_HITL_ACTIONS_EXPIRED,
    TOPIC_HITL_ACTION_EXPIRED,
    TOPIC_HITL_ACTION_UNDONE,
)
from services.hitl_service.routers.helpers import (
    as_utc as _as_utc,
)
from services.hitl_service.routers.helpers import (
    expire_record_if_stale as _expire_record_if_stale,
)
from services.hitl_service.routers.helpers import (
    publish_expired_events as _publish_expired_events,
)
from services.hitl_service.routers.helpers import (
    resolve_tenant as _resolve_tenant,
)
from services.hitl_service.schemas import (
    EditActionRequest,
    HITLActionResponse,
    HITLActionStatus,
    HITLEnqueueRequest,
    UndoActionRequest,
)
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.observability import register_observability
from shared.tracing import init_tracing

settings = get_hitl_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_hitl_db()
    await event_bus.start_producer()
    try:
        yield
    finally:
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace HITL Service",
    version="2.0.0",
    description="Human-in-the-Loop Approval Gate Microservice with Policy Engine, TTL, Idempotency & Undo",
    lifespan=lifespan,
)
metrics_registry = register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)
app.include_router(actions_router)
app.include_router(batch_actions_router)

__all__ = [
    "EditActionRequest",
    "HITLActionResponse",
    "HITLActionStatus",
    "HITLEnqueueRequest",
    "METRIC_HITL_ACTIONS_EXPIRED",
    "TOPIC_HITL_ACTION_EXPIRED",
    "TOPIC_HITL_ACTION_UNDONE",
    "UndoActionRequest",
    "WRITE_HANDLERS",
    "_as_utc",
    "_expire_record_if_stale",
    "_publish_expired_events",
    "_resolve_tenant",
    "app",
    "decide_action",
    "edit_pending_action",
    "enqueue_action",
    "event_bus",
    "get_action",
    "get_hitl_session",
    "health",
    "list_pending_actions",
    "metrics_registry",
    "policy_engine",
    "settings",
    "undo_action",
]

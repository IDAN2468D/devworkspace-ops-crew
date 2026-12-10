from typing import Any

import httpx
from fastapi import FastAPI

from services.api_gateway.a2a_router import create_a2a_router
from services.api_gateway.lifespan import (  # noqa: F401
    GatewaySettings,
    NormalizePathMiddleware,
    create_lifespan,
    get_gateway_settings,
)
from services.api_gateway.proxy_routes import (  # noqa: F401
    AUDIT_ALLOWED_ROLES,
    AUDIT_PREFIX,
    PUBLIC_PREFIXES,
    _client_rate_limit_key,
    _extract_token,
    _is_audit_path,
)
from services.api_gateway.proxy_routes import (
    _resolve_upstream as _resolve_upstream_with_settings,
)
from services.api_gateway.proxy_routes import (
    router as proxy_router,
)
from services.api_gateway.rate_limit import SlidingWindowRateLimiter
from services.api_gateway.simli_avatar import create_simli_avatar_router
from services.api_gateway.webhooks import create_webhooks_router
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.observability import register_observability
from shared.tracing import init_tracing

settings = get_gateway_settings()
rate_limiter = SlidingWindowRateLimiter(
    limit=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window_seconds,
    redis_url=settings.redis_url,
    redis_enabled=settings.redis_enabled,
)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)
lifespan = create_lifespan(event_bus)

app = FastAPI(
    title="DevWorkspace Ops Crew — API Gateway",
    version="2.0.0",
    description="Unified Microservices Gateway (Auth, HITL, RAG, Search/Elasticsearch, Scheduler, Notifications, Webhooks, Ops Agents + Kafka)",
    lifespan=lifespan,
)
app.add_middleware(NormalizePathMiddleware)
register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)
app.include_router(create_simli_avatar_router(settings))

ROUTE_MAP: list[tuple[str, str]] = [
    ("/api/v1/auth", settings.auth_service_url),
    ("/api/v1/hitl", settings.hitl_service_url),
    ("/api/v1/rag", settings.rag_service_url),
    ("/api/v1/ops", settings.ops_agent_service_url),
    ("/api/v1/mcp-server", settings.mcp_server_service_url),
    ("/api/v1/mcp", settings.ops_agent_service_url),
    ("/api/v1/search", settings.search_service_url),
    ("/api/v1/scheduler", settings.scheduler_service_url),
    ("/api/v1/notifications", settings.notification_service_url),
    ("/api/v1/audit", settings.audit_service_url),
]


def _resolve_upstream(path: str) -> str:
    return _resolve_upstream_with_settings(path, settings)


@app.get("/health")
async def aggregated_health() -> dict[str, Any]:
    services_health: dict[str, Any] = {}
    targets = {
        "auth-service": settings.auth_service_url,
        "hitl-service": settings.hitl_service_url,
        "rag-service": settings.rag_service_url,
        "ops-agent-service": settings.ops_agent_service_url,
        "search-service": settings.search_service_url,
        "scheduler-service": settings.scheduler_service_url,
        "notification-service": settings.notification_service_url,
        "mcp-server-service": settings.mcp_server_service_url,
        "audit-service": settings.audit_service_url,
    }
    async with httpx.AsyncClient(timeout=3.0) as client:
        for name, base_url in targets.items():
            try:
                resp = await client.get(f"{base_url.rstrip('/')}/health")
                services_health[name] = resp.json() if resp.status_code == 200 else {"status": "degraded"}
            except Exception as exc:
                services_health[name] = {"status": "unreachable", "error": str(exc)}
    return {
        "service": settings.service_name,
        "status": "ok",
        "auth_required": settings.auth_required,
        "services": services_health,
    }


# Mount webhooks & A2A routers BEFORE the catch-all /api/v1/{full_path:path} proxy route
app.include_router(create_webhooks_router(settings=settings, event_bus=event_bus))
app.include_router(create_a2a_router(settings=settings, event_bus=event_bus))
app.include_router(proxy_router)

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from services.auth_service import tenant_models as _tenant_models  # noqa: F401
from services.auth_service.config import get_auth_settings
from services.auth_service.db import get_auth_session, init_auth_db  # noqa: F401
from services.auth_service.routers.oauth import (  # noqa: F401
    GOOGLE_AUTH_URL,
    GOOGLE_USERINFO_URL,
    _exchange_google_code,
    _oauth_states,
)
from services.auth_service.routers.oauth import (
    router as oauth_router,
)
from services.auth_service.routers.tenants import router as tenants_router
from services.auth_service.routers.tokens import (  # noqa: F401
    GOOGLE_OAUTH_SCOPES,
    GOOGLE_TOKEN_URL,
    _create_jwt,
    _refresh_google_access_token,
    _save_google_mcp_token_file,
    _to_user_profile,
    bearer_scheme,
    get_current_user,
)
from services.auth_service.routers.tokens import (
    router as tokens_router,
)
from services.auth_service.routers.vault import router as vault_router
from services.auth_service.token_exchange_router import (
    router as token_exchange_router,
)
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.observability import register_observability
from shared.tracing import init_tracing

settings = get_auth_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_auth_db()
    await event_bus.start_producer()
    try:
        yield
    finally:
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace Auth Service",
    version="2.0.0",
    description="Dedicated Authentication & Google OAuth 2.0 Microservice",
    lifespan=lifespan,
)
register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)

app.include_router(oauth_router)
app.include_router(tokens_router)
app.include_router(token_exchange_router)
app.include_router(tenants_router)
app.include_router(vault_router)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "database_backend": "postgresql" if "postgresql" in settings.database_url else "sqlite",
    }

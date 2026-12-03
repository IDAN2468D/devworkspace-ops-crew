import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.datastructures import QueryParams
from starlette.types import ASGIApp, Receive, Scope, Send

from services.api_gateway.a2a_router import create_a2a_router
from services.api_gateway.rate_limit import SlidingWindowRateLimiter
from services.api_gateway.simli_avatar import create_simli_avatar_router
from services.api_gateway.sse_proxy import proxy_sse_stream
from services.api_gateway.webhooks import create_webhooks_router
from shared.auth_utils import DEFAULT_TENANT_ID, decode_jwt_token
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id, register_observability
from shared.rbac import Role, check_permission, parse_role
from shared.tracing import init_tracing, inject_trace_headers


class GatewaySettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "api-gateway"
    auth_service_url: str = "http://auth-service:8001"
    hitl_service_url: str = "http://hitl-service:8002"
    rag_service_url: str = "http://rag-service:8003"
    ops_agent_service_url: str = "http://ops-agent-service:8004"
    search_service_url: str = "http://search-service:8005"
    scheduler_service_url: str = "http://scheduler-service:8006"
    notification_service_url: str = "http://notification-service:8007"
    mcp_server_service_url: str = "http://mcp-server-service:8008"
    audit_service_url: str = "http://audit-service:8009"

    github_webhook_secret: str = ""
    gmail_webhook_token: str = ""
    alertmanager_webhook_secret: str = ""
    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    webhook_auto_triage: bool = False

    jwt_secret_key: str = "dev-insecure-change-in-production"
    jwt_algorithm: str = "HS256"
    auth_required: bool = False

    rate_limit_enabled: bool = True
    rate_limit_requests: int = 120
    rate_limit_window_seconds: int = 60
    redis_enabled: bool = False
    redis_url: str = "redis://redis:6379/0"

    simli_api_key: str = ""
    simli_face_id: str = "tmp9i8bbq7c"
    a2a_enabled: bool = True


@lru_cache
def get_gateway_settings() -> GatewaySettings:
    return GatewaySettings()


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


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await event_bus.start_producer()
    try:
        yield
    finally:
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace Ops Crew — API Gateway",
    version="2.0.0",
    description="Unified Microservices Gateway (Auth, HITL, RAG, Search/Elasticsearch, Scheduler, Notifications, Webhooks, Ops Agents + Kafka)",
    lifespan=lifespan,
)


class NormalizePathMiddleware:
    """Collapse accidental double slashes (e.g. //health when gateway_url has a trailing /)."""

    def __init__(self, asgi_app: ASGIApp) -> None:
        self.asgi_app = asgi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and "//" in scope.get("path", ""):
            scope = dict(scope)
            scope["path"] = re.sub(r"/{2,}", "/", scope["path"])
        await self.asgi_app(scope, receive, send)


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

_ROUTE_ATTRS: tuple[tuple[str, str], ...] = (
    ("/api/v1/auth", "auth_service_url"),
    ("/api/v1/hitl", "hitl_service_url"),
    ("/api/v1/rag", "rag_service_url"),
    ("/api/v1/ops", "ops_agent_service_url"),
    ("/api/v1/mcp-server", "mcp_server_service_url"),
    ("/api/v1/mcp", "ops_agent_service_url"),
    ("/api/v1/search", "search_service_url"),
    ("/api/v1/scheduler", "scheduler_service_url"),
    ("/api/v1/notifications", "notification_service_url"),
    ("/api/v1/audit", "audit_service_url"),
)

AUDIT_PREFIX = "/api/v1/audit"
AUDIT_ALLOWED_ROLES = frozenset({Role.ADMIN, Role.DEVELOPER})

PUBLIC_PREFIXES = (
    "/health",
    "/.well-known/agent-card.json",
    "/avatar",
    "/api/v1/avatar/simli/token",
    "/api/v1/avatar/tts",
    "/api/v1/auth/google/login",
    "/api/v1/auth/google/callback",
    "/api/v1/auth/logout",
    "/api/v1/webhooks",
    "/api/v1/notifications/telegram/callback",
    "/api/v1/notifications/slack/interactive",
)


def _is_audit_path(path: str) -> bool:
    return path == AUDIT_PREFIX or path.startswith(f"{AUDIT_PREFIX}/")


def _extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.cookies.get("ops_session")


def _enforce_gateway_security(request: Request) -> tuple[str | None, str | None]:
    path = request.url.path
    if any(path.startswith(prefix) for prefix in PUBLIC_PREFIXES):
        return None, None
    is_audit = _is_audit_path(path)
    token = _extract_token(request)
    if not token:
        if settings.auth_required or path.startswith("/api/v1/mcp") or is_audit:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required. Sign in via /api/v1/auth/google/login.",
            )
        explicit_role = request.headers.get("x-user-role")
        if explicit_role and not check_permission(explicit_role, request.method, path):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{explicit_role}' is forbidden from {request.method} {path}.",
            )
        return None, None
    claims = decode_jwt_token(token, settings.jwt_secret_key, settings.jwt_algorithm)
    role = parse_role(claims.get("role"), default=Role.VIEWER if is_audit else Role.DEVELOPER)
    tenant_id = str(claims.get("tenant_id") or DEFAULT_TENANT_ID)
    if is_audit and role not in AUDIT_ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role.value}' is forbidden from {request.method} {path}.",
        )
    if not check_permission(role, request.method, path):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role.value}' is forbidden from {request.method} {path}.",
        )
    return role.value, tenant_id


def _resolve_upstream(path: str) -> str:
    for prefix, attr in _ROUTE_ATTRS:
        if path == prefix or path.startswith(f"{prefix}/"):
            return str(getattr(settings, attr)).rstrip("/")
    raise HTTPException(status_code=404, detail=f"No upstream route for '{path}'")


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


def _client_rate_limit_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# Mount webhooks & A2A routers BEFORE the catch-all /api/v1/{full_path:path} proxy route
app.include_router(create_webhooks_router(settings=settings, event_bus=event_bus))
app.include_router(create_a2a_router(settings=settings, event_bus=event_bus))


@app.post("/api/v1/ops/run/stream")
async def proxy_ops_stream(request: Request) -> Response:
    rate_headers: dict[str, str] = {}
    if settings.rate_limit_enabled:
        rl_result = await rate_limiter.check(
            key=_client_rate_limit_key(request),
            limit=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )
        rate_headers = {
            "X-RateLimit-Limit": str(rl_result.limit),
            "X-RateLimit-Remaining": str(rl_result.remaining),
        }
        if not rl_result.allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": {
                        "code": status.HTTP_429_TOO_MANY_REQUESTS,
                        "detail": "Rate limit exceeded. Please retry later.",
                        "service": settings.service_name,
                        "path": request.url.path,
                        "timestamp": datetime.now(UTC).isoformat(),
                    },
                    "detail": "Rate limit exceeded. Please retry later.",
                },
                headers={"Retry-After": str(rl_result.retry_after), **rate_headers},
            )

    role_claim, tenant_claim = _enforce_gateway_security(request)
    upstream_url = f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run/stream"
    strip_headers = {"host", "content-length"}
    if role_claim:
        strip_headers.add("x-user-role")
    if tenant_claim:
        strip_headers.add("x-tenant-id")
    forwarded_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in strip_headers
    }
    if role_claim:
        forwarded_headers["X-User-Role"] = role_claim
    if tenant_claim:
        forwarded_headers["X-Tenant-ID"] = tenant_claim
    corr_id = get_correlation_id() or request.headers.get(CORRELATION_ID_HEADER)
    if corr_id:
        forwarded_headers[CORRELATION_ID_HEADER] = corr_id
    inject_trace_headers(forwarded_headers)

    return await proxy_sse_stream(
        request=request,
        upstream_url=upstream_url,
        forwarded_headers=forwarded_headers,
        extra_response_headers=rate_headers,
    )


@app.api_route("/api/v1/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_api(full_path: str, request: Request) -> Response:
    rate_headers: dict[str, str] = {}
    if settings.rate_limit_enabled:
        rl_result = await rate_limiter.check(
            key=_client_rate_limit_key(request),
            limit=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )
        rate_headers = {
            "X-RateLimit-Limit": str(rl_result.limit),
            "X-RateLimit-Remaining": str(rl_result.remaining),
        }
        if not rl_result.allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": {
                        "code": status.HTTP_429_TOO_MANY_REQUESTS,
                        "detail": "Rate limit exceeded. Please retry later.",
                        "service": settings.service_name,
                        "path": request.url.path,
                        "timestamp": datetime.now(UTC).isoformat(),
                    },
                    "detail": "Rate limit exceeded. Please retry later.",
                },
                headers={
                    "Retry-After": str(rl_result.retry_after),
                    **rate_headers,
                },
            )

    role_claim, tenant_claim = _enforce_gateway_security(request)
    is_audit = _is_audit_path(request.url.path)
    upstream_base = _resolve_upstream(request.url.path)
    upstream_url = f"{upstream_base}{request.url.path}"

    strip_headers = {"host", "content-length"}
    if role_claim or is_audit:
        strip_headers.add("x-user-role")
    if tenant_claim or is_audit:
        strip_headers.add("x-tenant-id")
    forwarded_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in strip_headers
    }
    if role_claim:
        forwarded_headers["X-User-Role"] = role_claim
    if tenant_claim:
        forwarded_headers["X-Tenant-ID"] = tenant_claim
    corr_id = get_correlation_id() or request.headers.get(CORRELATION_ID_HEADER)
    if corr_id:
        forwarded_headers[CORRELATION_ID_HEADER] = corr_id
    inject_trace_headers(forwarded_headers)

    upstream_params = request.query_params
    if is_audit and tenant_claim:
        filtered_params = [
            (k, v)
            for k, v in request.query_params.multi_items()
            if k.lower() != "tenant_id"
        ]
        filtered_params.append(("tenant_id", tenant_claim))
        upstream_params = QueryParams(filtered_params)

    body = await request.body()

    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            upstream_resp = await client.request(
                method=request.method,
                url=upstream_url,
                params=upstream_params,
                headers=forwarded_headers,
                content=body,
            )
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Upstream service unavailable ({upstream_base}): {exc}",
            ) from exc

    excluded = {"content-encoding", "transfer-encoding", "connection", "content-length"}
    response_headers = {
        k: v for k, v in upstream_resp.headers.items() if k.lower() not in excluded
    }
    response_headers.update(rate_headers)
    return Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        headers=response_headers,
        media_type=upstream_resp.headers.get("content-type"),
    )

"""API Gateway security enforcement, JWT validation, and upstream route resolution."""

from __future__ import annotations

from fastapi import HTTPException, Request, status

from shared.auth_utils import DEFAULT_TENANT_ID, decode_jwt_token
from shared.rbac import Role, check_permission, parse_role

_ROUTE_ATTRS: tuple[tuple[str, str], ...] = (
    ("/api/v1/auth", "auth_service_url"),
    ("/api/v1/hitl", "hitl_service_url"),
    ("/api/v1/rag", "rag_service_url"),
    ("/api/v1/ops", "ops_agent_service_url"),
    ("/api/v1/playbooks", "ops_agent_service_url"),
    ("/api/v1/catalog", "ops_agent_service_url"),
    ("/api/v1/mcp-server", "mcp_server_service_url"),
    ("/api/v1/mcp", "ops_agent_service_url"),
    ("/api/v1/search", "search_service_url"),
    ("/api/v1/scheduler", "scheduler_service_url"),
    ("/api/v1/notifications", "notification_service_url"),
    ("/api/v1/audit", "audit_service_url"),
    ("/api/v1/webhooks/dlq", "webhook_ingestion_service_url"),
    ("/api/v1/oref", "oref_alerts_service_url"),
)

AUDIT_PREFIX = "/api/v1/audit"
WEBHOOK_DLQ_PREFIX = "/api/v1/webhooks/dlq"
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


def _client_rate_limit_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_public_path(path: str) -> bool:
    if path == WEBHOOK_DLQ_PREFIX or path.startswith(f"{WEBHOOK_DLQ_PREFIX}/"):
        return False
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in PUBLIC_PREFIXES)


def _enforce_gateway_security(request: Request, settings) -> tuple[str | None, str | None]:
    path = request.url.path
    if _is_public_path(path):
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


def _resolve_upstream(path: str, settings) -> str:
    for prefix, attr in _ROUTE_ATTRS:
        if path == prefix or path.startswith(f"{prefix}/"):
            return str(getattr(settings, attr)).rstrip("/")
    raise HTTPException(status_code=404, detail=f"No upstream route for '{path}'")

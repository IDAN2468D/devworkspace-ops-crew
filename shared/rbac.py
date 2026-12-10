from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status

from shared.auth_utils import DEFAULT_ROLE, DEFAULT_TENANT_ID, decode_jwt_token
from shared.rbac_matrix import (  # noqa: F401
    _ADMIN_ONLY_PREFIXES,
    _ADMIN_ONLY_TOOLS,
    _PHASE7_READ_ONLY_MCP_TOOLS,
    _PHASE9_READ_ONLY_MCP_TOOLS,
    _READ_ONLY_METHODS,
    _VIEWER_ALLOWED_MCP_RESOURCE_PREFIXES,
    _VIEWER_ALLOWED_MCP_TOOLS,
    _VIEWER_ALLOWED_OPS_TOOLS,
    _VIEWER_ALLOWED_POST_PREFIXES,
    _WEBHOOK_RESTRICTED_TOOLS,
    PHASE9_AGENT_PERMISSIONS,
    Role,
    TenantContext,
    TriggerSource,
)


def parse_trigger_source(
    value: str | TriggerSource | None, default: TriggerSource = TriggerSource.USER
) -> TriggerSource:
    if isinstance(value, TriggerSource):
        return value
    if not value:
        return default
    try:
        return TriggerSource(str(value).strip().lower())
    except ValueError:
        return default


def parse_role(value: str | Role | None, default: Role = Role.DEVELOPER) -> Role:
    if isinstance(value, Role):
        return value
    if not value:
        return default
    try:
        return Role(str(value).strip().lower())
    except ValueError:
        return default


def _normalize_path(path: str) -> str:
    clean = (path or "/").split("?", 1)[0].strip().lower()
    return clean if clean.startswith("/") else f"/{clean}"


def check_permission(role: Role | str, method: str, path: str) -> bool:
    resolved = parse_role(role, default=Role.VIEWER)
    verb = (method or "GET").strip().upper()
    norm_path = _normalize_path(path)
    if resolved is Role.ADMIN:
        return True
    if any(norm_path.startswith(prefix) for prefix in _ADMIN_ONLY_PREFIXES):
        return False
    if resolved is Role.DEVELOPER:
        return True
    if "/ops/run" in norm_path or "/hitl/approve" in norm_path or "/hitl/reject" in norm_path:
        return False
    if norm_path.startswith("/api/v1/hitl/") and (
        norm_path.endswith("/approve") or norm_path.endswith("/reject")
    ):
        return False
    if verb in _READ_ONLY_METHODS:
        return True
    return verb == "POST" and any(norm_path.startswith(p) for p in _VIEWER_ALLOWED_POST_PREFIXES)


def check_mcp_tool_permission(role: Role | str, tool_name: str) -> bool:
    resolved = parse_role(role, default=Role.VIEWER)
    clean_tool = (tool_name or "").strip()
    if clean_tool in _ADMIN_ONLY_TOOLS:
        return resolved is Role.ADMIN
    if resolved in (Role.ADMIN, Role.DEVELOPER):
        return True
    return clean_tool in _VIEWER_ALLOWED_MCP_TOOLS


def check_ops_restart_permission(role: Role | str) -> bool:
    return parse_role(role, default=Role.VIEWER) is Role.ADMIN


def check_agent_tool_permission(agent_name: str, tool_name: str) -> bool:
    clean_tool = (tool_name or "").strip()
    allowed = PHASE9_AGENT_PERMISSIONS.get(agent_name)
    if allowed is None:
        return clean_tool not in _ADMIN_ONLY_TOOLS
    return clean_tool in allowed


def check_tool_rbac(
    role: Role | str,
    tool_name: str,
    *,
    trigger_source: TriggerSource | str = TriggerSource.USER,
    hitl_approved: bool = False,
) -> tuple[bool, str]:
    resolved_role = parse_role(role, default=Role.VIEWER)
    resolved_trigger = parse_trigger_source(trigger_source, default=TriggerSource.USER)
    clean_tool = (tool_name or "").strip()
    if clean_tool in _ADMIN_ONLY_TOOLS and resolved_role is not Role.ADMIN:
        return False, f"admin_required:{resolved_role.value}:{clean_tool}"
    if resolved_role is Role.VIEWER and clean_tool not in (_VIEWER_ALLOWED_MCP_TOOLS | _VIEWER_ALLOWED_OPS_TOOLS):
        return False, f"role_forbidden:viewer:{clean_tool}"
    if resolved_trigger is TriggerSource.WEBHOOK and clean_tool in _WEBHOOK_RESTRICTED_TOOLS and not hitl_approved:
        return False, f"webhook_requires_hitl:{clean_tool}"
    return True, "ok"


def check_mcp_resource_permission(role: Role | str, uri: str) -> bool:
    resolved = parse_role(role, default=Role.VIEWER)
    if resolved in (Role.ADMIN, Role.DEVELOPER):
        return True
    clean_uri = (uri or "").strip().lower()
    if clean_uri.startswith("workspace://events/"):
        return False
    return any(clean_uri.startswith(prefix) for prefix in _VIEWER_ALLOWED_MCP_RESOURCE_PREFIXES)


def extract_tenant_context(
    request: Request, *, jwt_secret: str | None = None, jwt_algorithm: str = "HS256"
) -> TenantContext:
    auth_header = request.headers.get("authorization", "")
    if jwt_secret and auth_header.lower().startswith("bearer "):
        claims = decode_jwt_token(auth_header[7:].strip(), jwt_secret, jwt_algorithm)
        return TenantContext(
            tenant_id=str(claims.get("tenant_id") or DEFAULT_TENANT_ID),
            role=parse_role(claims.get("role"), default=Role.DEVELOPER),
            user_id=claims.get("sub"),
            email=claims.get("email"),
        )
    tenant_id = request.headers.get("x-tenant-id", "").strip() or DEFAULT_TENANT_ID
    role = parse_role(request.headers.get("x-user-role") or DEFAULT_ROLE, default=Role.DEVELOPER)
    return TenantContext(tenant_id=tenant_id, role=role)


def get_tenant_context(request: Request) -> TenantContext:
    return extract_tenant_context(request)


def require_role(*allowed_roles: Role | str) -> Callable[..., TenantContext]:
    allowed = {parse_role(r, default=Role.ADMIN) for r in allowed_roles}

    def _dependency(ctx: TenantContext = Depends(get_tenant_context)) -> TenantContext:
        if ctx.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{ctx.role.value}' is not authorized for this resource.",
            )
        return ctx

    return _dependency


def require_permission(
    *, jwt_secret: str | None = None, jwt_algorithm: str = "HS256"
) -> Callable[..., TenantContext]:
    def _dependency(request: Request) -> TenantContext:
        ctx = extract_tenant_context(request, jwt_secret=jwt_secret, jwt_algorithm=jwt_algorithm)
        if not check_permission(ctx.role, request.method, request.url.path):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{ctx.role.value}' is forbidden from {request.method} {request.url.path}.",
            )
        return ctx

    return _dependency

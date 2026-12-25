"""API Gateway proxy for Phase 31 SaaS multi-tenant onboarding & BYOK Vault."""

from __future__ import annotations

import re

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status

from services.api_gateway.security import _extract_token
from shared.auth_utils import DEFAULT_TENANT_ID, decode_jwt_token
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.rbac import Role, parse_role
from shared.tracing import inject_trace_headers

_INVITE_ACCEPT_RE = re.compile(r"^/api/v1/tenants/invites/[^/]+/accept$")
_EXCLUDED_RESP_HEADERS = frozenset({"content-encoding", "transfer-encoding", "connection", "content-length"})


def _build_proxy_headers(request: Request, role: Role, tenant_id: str) -> dict[str, str]:
    strip = {"host", "content-length", "x-user-role", "x-tenant-id"}
    headers = {k: v for k, v in request.headers.items() if k.lower() not in strip}
    headers["X-User-Role"] = role.value
    headers["X-Tenant-ID"] = tenant_id
    corr_id = get_correlation_id() or request.headers.get(CORRELATION_ID_HEADER)
    if corr_id:
        headers[CORRELATION_ID_HEADER] = corr_id
    inject_trace_headers(headers)
    return headers


def create_tenants_vault_router(settings) -> APIRouter:
    """Create the JWT-enforced, anti-spoofing proxy router for /api/v1/tenants*."""
    router = APIRouter(tags=["saas-tenants-proxy"])

    @router.api_route("/api/v1/tenants", methods=["GET", "POST"])
    @router.api_route(
        "/api/v1/tenants/{full_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    )
    async def proxy_tenants_vault(request: Request, full_path: str = "") -> Response:
        path = request.url.path
        token = _extract_token(request)
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error_code": "AUTH_REQUIRED", "detail": "JWT authentication required for tenant endpoints."},
            )
        claims = decode_jwt_token(token, settings.jwt_secret_key, settings.jwt_algorithm)
        role = parse_role(claims.get("role"), default=Role.VIEWER)
        tenant_id = str(claims.get("tenant_id") or DEFAULT_TENANT_ID)

        if (
            role is Role.VIEWER
            and request.method.upper() not in ("GET", "HEAD", "OPTIONS")
            and not _INVITE_ACCEPT_RE.match(path)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error_code": "INSUFFICIENT_ROLE", "detail": f"Role 'viewer' is forbidden from {request.method} {path}."},
            )

        upstream_base = str(settings.auth_service_url).rstrip("/")
        forwarded_headers = _build_proxy_headers(request, role, tenant_id)
        body = await request.body()
        shared_client = getattr(request.app.state, "http_client", None)
        try:
            if shared_client is not None:
                upstream_resp = await shared_client.request(
                    method=request.method,
                    url=f"{upstream_base}{path}",
                    params=request.query_params,
                    headers=forwarded_headers,
                    content=body,
                )
            else:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    upstream_resp = await client.request(
                        method=request.method,
                        url=f"{upstream_base}{path}",
                        params=request.query_params,
                        headers=forwarded_headers,
                        content=body,
                    )
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"auth-service unavailable ({upstream_base}): {exc}",
            ) from exc

        resp_headers = {k: v for k, v in upstream_resp.headers.items() if k.lower() not in _EXCLUDED_RESP_HEADERS}
        return Response(
            content=upstream_resp.content,
            status_code=upstream_resp.status_code,
            headers=resp_headers,
            media_type=upstream_resp.headers.get("content-type"),
        )

    return router

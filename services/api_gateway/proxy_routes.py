"""API Gateway rate limiting and reverse-proxy route handlers."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from starlette.datastructures import QueryParams

from services.api_gateway.security import (  # noqa: F401
    AUDIT_ALLOWED_ROLES,
    AUDIT_PREFIX,
    PUBLIC_PREFIXES,
    _client_rate_limit_key,
    _enforce_gateway_security,
    _extract_token,
    _is_audit_path,
    _resolve_upstream,
)
from services.api_gateway.sse_proxy import proxy_sse_stream
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.tracing import inject_trace_headers

router = APIRouter()


async def _check_rate_limit(request: Request, settings, rate_limiter) -> tuple[dict[str, str], JSONResponse | None]:
    if not settings.rate_limit_enabled:
        return {}, None
    rl = await rate_limiter.check(
        key=_client_rate_limit_key(request),
        limit=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )
    headers = {"X-RateLimit-Limit": str(rl.limit), "X-RateLimit-Remaining": str(rl.remaining)}
    if rl.allowed:
        return headers, None
    return headers, JSONResponse(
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
        headers={"Retry-After": str(rl.retry_after), **headers},
    )


def _build_forwarded_headers(
    request: Request, role_claim: str | None, tenant_claim: str | None, *, strip_audit: bool = False
) -> dict[str, str]:
    strip = {"host", "content-length"}
    if role_claim or strip_audit:
        strip.add("x-user-role")
    if tenant_claim or strip_audit:
        strip.add("x-tenant-id")
    headers = {k: v for k, v in request.headers.items() if k.lower() not in strip}
    if role_claim:
        headers["X-User-Role"] = role_claim
    if tenant_claim:
        headers["X-Tenant-ID"] = tenant_claim
    corr_id = get_correlation_id() or request.headers.get(CORRELATION_ID_HEADER)
    if corr_id:
        headers[CORRELATION_ID_HEADER] = corr_id
    inject_trace_headers(headers)
    return headers


@router.post("/api/v1/ops/run/stream")
@router.post("/api/v1/ops/apev/stream")
async def proxy_ops_stream(request: Request) -> Response:
    from services.api_gateway import main as gw

    rate_headers, blocked = await _check_rate_limit(request, gw.settings, gw.rate_limiter)
    if blocked is not None:
        return blocked
    role_claim, tenant_claim = _enforce_gateway_security(request, gw.settings)
    upstream_url = f"{gw.settings.ops_agent_service_url.rstrip('/')}{request.url.path}"
    forwarded_headers = _build_forwarded_headers(request, role_claim, tenant_claim)
    return await proxy_sse_stream(
        request=request, upstream_url=upstream_url,
        forwarded_headers=forwarded_headers, extra_response_headers=rate_headers,
    )


@router.api_route("/api/v1/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_api(full_path: str, request: Request) -> Response:
    from services.api_gateway import main as gw

    rate_headers, blocked = await _check_rate_limit(request, gw.settings, gw.rate_limiter)
    if blocked is not None:
        return blocked
    role_claim, tenant_claim = _enforce_gateway_security(request, gw.settings)
    is_audit = _is_audit_path(request.url.path)
    upstream_base = _resolve_upstream(request.url.path, gw.settings)
    forwarded_headers = _build_forwarded_headers(request, role_claim, tenant_claim, strip_audit=is_audit)

    upstream_params = request.query_params
    if is_audit and tenant_claim:
        filtered = [(k, v) for k, v in request.query_params.multi_items() if k.lower() != "tenant_id"]
        filtered.append(("tenant_id", tenant_claim))
        upstream_params = QueryParams(filtered)

    body = await request.body()
    shared_client = getattr(request.app.state, "http_client", None)
    try:
        if shared_client is not None:
            upstream_resp = await shared_client.request(
                method=request.method, url=f"{upstream_base}{request.url.path}",
                params=upstream_params, headers=forwarded_headers, content=body,
            )
        else:
            async with httpx.AsyncClient(timeout=60.0) as client:
                upstream_resp = await client.request(
                    method=request.method, url=f"{upstream_base}{request.url.path}",
                    params=upstream_params, headers=forwarded_headers, content=body,
                )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Upstream service unavailable ({upstream_base}): {exc}",
        ) from exc

    excluded = {"content-encoding", "transfer-encoding", "connection", "content-length"}
    response_headers = {k: v for k, v in upstream_resp.headers.items() if k.lower() not in excluded}
    response_headers.update(rate_headers)
    return Response(
        content=upstream_resp.content, status_code=upstream_resp.status_code,
        headers=response_headers, media_type=upstream_resp.headers.get("content-type"),
    )

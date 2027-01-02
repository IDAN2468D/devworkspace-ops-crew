"""API Gateway proxy for Memory Conflict Inbox (/api/v1/memory/conflicts/*)."""

from __future__ import annotations

from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status
from starlette.datastructures import QueryParams

from services.api_gateway.security import _enforce_gateway_security
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.tracing import inject_trace_headers

_EXCLUDED_RESP_HEADERS = frozenset({"content-encoding", "transfer-encoding", "connection", "content-length"})


def _build_headers(request: Request, role_claim: str | None, tenant_claim: str | None) -> dict[str, str]:
    strip = {"host", "content-length"}
    if role_claim:
        strip.add("x-user-role")
    if tenant_claim:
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


def create_memory_conflicts_router(settings) -> APIRouter:
    """Proxy /api/v1/memory/conflicts* to memory-consolidation-service /memory/conflicts*."""
    router = APIRouter(tags=["memory-conflicts-proxy"])

    async def _forward(request: Request, upstream_path: str) -> Response:
        role_claim, tenant_claim = _enforce_gateway_security(request, settings)
        base = str(getattr(settings, "memory_consolidation_service_url", "http://memory-consolidation-service:8012")).rstrip("/")
        params = request.query_params
        if tenant_claim:
            filtered = [(k, v) for k, v in request.query_params.multi_items() if k.lower() != "tenant_id"]
            filtered.append(("tenant_id", tenant_claim))
            params = QueryParams(filtered)
        headers = _build_headers(request, role_claim, tenant_claim)
        body = await request.body()
        shared_client = getattr(request.app.state, "http_client", None)
        try:
            if shared_client is not None:
                upstream = await shared_client.request(
                    method=request.method, url=f"{base}{upstream_path}",
                    params=params, headers=headers, content=body,
                )
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    upstream = await client.request(
                        method=request.method, url=f"{base}{upstream_path}",
                        params=params, headers=headers, content=body,
                    )
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"memory-consolidation-service unavailable ({base}): {exc}",
            ) from exc
        resp_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in _EXCLUDED_RESP_HEADERS}
        return Response(
            content=upstream.content, status_code=upstream.status_code,
            headers=resp_headers, media_type=upstream.headers.get("content-type"),
        )

    @router.get("/api/v1/memory/conflicts")
    async def proxy_list_conflicts(request: Request) -> Response:
        return await _forward(request, "/memory/conflicts")

    @router.post("/api/v1/memory/conflicts/{conflict_id}/resolve")
    async def proxy_resolve_conflict(conflict_id: str, request: Request) -> Response:
        return await _forward(request, f"/memory/conflicts/{quote(conflict_id, safe='')}/resolve")

    return router


__all__ = ["create_memory_conflicts_router"]

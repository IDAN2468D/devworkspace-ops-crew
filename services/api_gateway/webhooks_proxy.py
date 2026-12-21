"""Reverse-proxy helper forwarding webhook ingestion routes to webhook_ingestion_service."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status

from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.tracing import inject_trace_headers

_EXCLUDED_REQ_HEADERS = frozenset({"host", "content-length"})
_EXCLUDED_RESP_HEADERS = frozenset({"content-encoding", "transfer-encoding", "connection", "content-length"})
_ALLOWED_PROVIDERS = frozenset({"github", "gmail", "alertmanager", "whatsapp"})


async def forward_webhook_to_ingestion(request: Request, settings: Any, provider: str) -> Response:
    """Forward raw webhook request (preserving body and HMAC headers) to webhook_ingestion_service."""
    prov_key = (provider or "").strip().lower()
    if prov_key not in _ALLOWED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unsupported webhook provider '{provider}'.",
        )
    base_url = str(getattr(settings, "webhook_ingestion_service_url", "http://webhook-ingestion-service:8010")).rstrip("/")
    upstream_url = f"{base_url}/webhooks/{prov_key}"
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _EXCLUDED_REQ_HEADERS}
    corr_id = get_correlation_id() or request.headers.get(CORRELATION_ID_HEADER)
    if corr_id:
        headers[CORRELATION_ID_HEADER] = corr_id
    inject_trace_headers(headers)

    body = await request.body()
    shared_client = getattr(request.app.state, "http_client", None)
    try:
        if shared_client is not None:
            upstream_resp = await shared_client.post(upstream_url, content=body, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=30.0) as client:
                upstream_resp = await client.post(upstream_url, content=body, headers=headers)
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"webhook-ingestion-service unavailable ({base_url}): {exc}",
        ) from exc

    resp_headers = {k: v for k, v in upstream_resp.headers.items() if k.lower() not in _EXCLUDED_RESP_HEADERS}
    return Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        headers=resp_headers,
        media_type=upstream_resp.headers.get("content-type"),
    )


async def proxy_webhook_if_enabled(request: Request, settings: Any, provider: str) -> Response | None:
    """Forward webhook to webhook_ingestion_service when settings.webhook_proxy_enabled is True."""
    if not getattr(settings, "webhook_proxy_enabled", False):
        return None
    return await forward_webhook_to_ingestion(request, settings, provider)


def register_proxy_webhooks(router: APIRouter, settings: Any) -> None:
    """Mount WhatsApp and explicit /ingest/{provider} proxy routes onto the webhooks router."""

    @router.post("/whatsapp")
    async def whatsapp_webhook(request: Request) -> Response:
        return await forward_webhook_to_ingestion(request, settings, "whatsapp")

    @router.post("/ingest/{provider}")
    async def ingest_webhook_proxy(provider: str, request: Request) -> Response:
        return await forward_webhook_to_ingestion(request, settings, provider)

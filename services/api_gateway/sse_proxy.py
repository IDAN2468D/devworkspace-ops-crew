import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
from fastapi import HTTPException, Request, status
from fastapi.responses import StreamingResponse

SSE_RESPONSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _default_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0),
    )


async def proxy_sse_stream(
    *,
    request: Request,
    upstream_url: str,
    forwarded_headers: dict[str, str],
    extra_response_headers: dict[str, str] | None = None,
    client_factory: Callable[[], Any] | None = None,
) -> StreamingResponse:
    """Unbuffered async SSE proxy from API Gateway to an upstream streaming endpoint."""
    body = await request.body()
    factory = client_factory or _default_client_factory
    client = factory()

    try:
        stream_ctx = client.stream(
            method=request.method,
            url=upstream_url,
            params=request.query_params,
            headers=forwarded_headers,
            content=body,
        )
        upstream_resp = await stream_ctx.__aenter__()
    except httpx.RequestError as exc:
        await client.aclose()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Upstream SSE service unavailable ({upstream_url}): {exc}",
        ) from exc

    async def _chunk_generator() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream_resp.aiter_bytes():
                if chunk:
                    yield chunk
        except httpx.RequestError as exc:
            err_payload = json.dumps({"event": "error", "data": {"detail": str(exc)}})
            yield f"event: error\ndata: {err_payload}\n\n".encode()
        finally:
            await stream_ctx.__aexit__(None, None, None)
            await client.aclose()

    excluded = {"content-encoding", "transfer-encoding", "connection", "content-length"}
    headers = {
        k: v for k, v in upstream_resp.headers.items() if k.lower() not in excluded
    }
    headers.update(SSE_RESPONSE_HEADERS)
    if extra_response_headers:
        headers.update(extra_response_headers)

    return StreamingResponse(
        _chunk_generator(),
        status_code=upstream_resp.status_code,
        headers=headers,
        media_type="text/event-stream",
    )

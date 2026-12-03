"""Unbuffered async SSE proxy with optional sentence-level chunking for real-time Voice/Avatar."""

from __future__ import annotations

import json
import re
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

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。؟])\s+|\n+")


class SentenceStreamBuffer:
    """Incrementally buffers streamed text tokens and yields complete sentences immediately."""

    def __init__(self) -> None:
        self._buf: str = ""

    def feed(self, text: str) -> list[str]:
        """Append incoming token/text and return any newly completed sentences."""
        if not text:
            return []
        self._buf += text
        parts = _SENTENCE_SPLIT_RE.split(self._buf)
        if len(parts) <= 1:
            return []
        completed = [p.strip() for p in parts[:-1] if p.strip()]
        self._buf = parts[-1]
        return completed

    def flush(self) -> list[str]:
        """Flush any remaining buffered text at end-of-stream."""
        rem = self._buf.strip()
        self._buf = ""
        return [rem] if rem else []


def extract_text_from_sse_frame(raw_frame: str) -> str:
    """Extract incremental text content from an SSE data frame (token/delta/chunk/final_answer)."""
    data_lines = [ln[5:].strip() for ln in raw_frame.splitlines() if ln.startswith("data:")]
    if not data_lines:
        return ""
    raw_data = "\n".join(data_lines)
    if not raw_data or raw_data == "[DONE]":
        return ""
    try:
        parsed = json.loads(raw_data)
    except json.JSONDecodeError:
        return raw_data
    if not isinstance(parsed, dict):
        return ""
    event_name = str(parsed.get("event") or "").lower()
    payload = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
    if event_name in ("token", "delta", "chunk", "text", ""):
        for key in ("text", "token", "delta", "content", "chunk"):
            val = payload.get(key)
            if isinstance(val, str) and val:
                return val
    if event_name == "final_answer":
        val = payload.get("supervisor_output") or payload.get("text")
        if isinstance(val, str) and val:
            return val
    return ""


async def iter_sse_sentences(byte_stream: AsyncIterator[bytes]) -> AsyncIterator[str]:
    """Consume raw SSE byte chunks and yield complete sentences as soon as each finishes."""
    buf = SentenceStreamBuffer()
    raw_acc = ""
    emitted_any_stream_token = False

    async for chunk in byte_stream:
        if not chunk:
            continue
        raw_acc += chunk.decode("utf-8", errors="ignore")
        while "\n\n" in raw_acc:
            frame, raw_acc = raw_acc.split("\n\n", 1)
            if "final_answer" in frame and emitted_any_stream_token:
                continue
            piece = extract_text_from_sse_frame(frame)
            if not piece:
                continue
            if "final_answer" not in frame:
                emitted_any_stream_token = True
            for sentence in buf.feed(piece):
                yield sentence

    if raw_acc.strip():
        piece = extract_text_from_sse_frame(raw_acc)
        if piece and not ("final_answer" in raw_acc and emitted_any_stream_token):
            for sentence in buf.feed(piece):
                yield sentence

    for tail in buf.flush():
        yield tail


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
    emit_sentence_events: bool | None = None,
) -> StreamingResponse:
    """Unbuffered async SSE proxy from API Gateway to an upstream streaming endpoint."""
    body = await request.body()
    factory = client_factory or _default_client_factory
    client = factory()

    if emit_sentence_events is None:
        voice_hdr = str(request.headers.get("x-voice-stream") or "").strip().lower()
        query_flag = str(request.query_params.get("sentence_stream") or "").strip().lower()
        sentence_mode = voice_hdr in ("1", "true", "yes") or query_flag in ("1", "true", "yes")
    else:
        sentence_mode = emit_sentence_events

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
        sentence_buf = SentenceStreamBuffer() if sentence_mode else None
        raw_acc = ""
        sentence_idx = 0
        saw_token = False
        try:
            async for chunk in upstream_resp.aiter_bytes():
                if not chunk:
                    continue
                yield chunk
                if sentence_buf is not None:
                    raw_acc += chunk.decode("utf-8", errors="ignore")
                    while "\n\n" in raw_acc:
                        frame, raw_acc = raw_acc.split("\n\n", 1)
                        is_final = "final_answer" in frame
                        if is_final and saw_token:
                            continue
                        piece = extract_text_from_sse_frame(frame)
                        if not piece:
                            continue
                        if not is_final:
                            saw_token = True
                        for sentence in sentence_buf.feed(piece):
                            evt = json.dumps({"event": "sentence", "data": {"index": sentence_idx, "sentence": sentence}})
                            yield f"event: sentence\ndata: {evt}\n\n".encode()
                            sentence_idx += 1
            if sentence_buf is not None:
                for tail in sentence_buf.flush():
                    evt = json.dumps({"event": "sentence", "data": {"index": sentence_idx, "sentence": tail}})
                    yield f"event: sentence\ndata: {evt}\n\n".encode()
                    sentence_idx += 1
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

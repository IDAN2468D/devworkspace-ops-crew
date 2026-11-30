from __future__ import annotations

import logging
import os
import re
import secrets
from collections.abc import Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

TRACEPARENT_HEADER = "traceparent"
_TRACEPARENT_RE = re.compile(r"^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
traceparent_ctx: ContextVar[str] = ContextVar("traceparent", default="")


@dataclass(frozen=True)
class TracingHandle:
    service_name: str
    mode: str  # "otlp" | "noop"
    otlp_endpoint: str
    enabled: bool


def generate_traceparent(
    trace_id: str | None = None,
    span_id: str | None = None,
    sampled: bool = True,
) -> str:
    """Create a W3C traceparent header value (version 00)."""
    tid = (trace_id or secrets.token_hex(16)).lower()
    sid = (span_id or secrets.token_hex(8)).lower()
    flags = "01" if sampled else "00"
    return f"00-{tid}-{sid}-{flags}"


def parse_traceparent(header_value: str) -> dict[str, str] | None:
    """Parse a W3C traceparent header into its components, or return None if invalid."""
    match = _TRACEPARENT_RE.match((header_value or "").strip().lower())
    if not match:
        return None
    version, trace_id, parent_id, flags = match.groups()
    if trace_id == "0" * 32 or parent_id == "0" * 16:
        return None
    return {"version": version, "trace_id": trace_id, "parent_id": parent_id, "flags": flags}


def get_current_traceparent() -> str:
    """Return active W3C traceparent from contextvars (or empty string)."""
    return traceparent_ctx.get()


def extract_traceparent(
    headers: Mapping[str, Any] | Iterable[tuple[bytes | str, bytes | str]] | None,
) -> str:
    """Extract a valid W3C traceparent from HTTP dict, ASGI scope headers, or Kafka headers."""
    if not headers:
        return ""
    items = headers.items() if isinstance(headers, Mapping) else headers
    for raw_k, raw_v in items:
        key = raw_k.decode("latin-1") if isinstance(raw_k, bytes) else str(raw_k)
        if key.lower() == TRACEPARENT_HEADER:
            val = raw_v.decode("latin-1") if isinstance(raw_v, bytes) else str(raw_v)
            if parse_traceparent(val):
                return val.strip().lower()
    return ""


def inject_trace_headers(
    headers: dict[str, str] | None = None,
    *,
    create_if_missing: bool = True,
) -> dict[str, str]:
    """Return a header dict with W3C traceparent populated for outbound httpx/Kafka calls."""
    merged = dict(headers or {})
    existing = extract_traceparent(merged)
    if existing:
        merged[TRACEPARENT_HEADER] = existing
        return merged
    active = get_current_traceparent()
    if not active and create_if_missing:
        active = generate_traceparent()
    if active:
        merged[TRACEPARENT_HEADER] = active
    return merged


def inject_kafka_trace_headers(
    headers: list[tuple[str, bytes]] | None = None,
) -> list[tuple[str, bytes]]:
    """Append W3C traceparent to Kafka message headers if not already present."""
    result = list(headers or [])
    if not any(k.lower() == TRACEPARENT_HEADER for k, _ in result):
        tp = get_current_traceparent() or generate_traceparent()
        result.append((TRACEPARENT_HEADER, tp.encode("utf-8")))
    return result


class TraceContextMiddleware:
    """Pure ASGI middleware propagating W3C traceparent across FastAPI requests."""

    def __init__(self, app: ASGIApp, service_name: str) -> None:
        self.app = app
        self.service_name = service_name

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = extract_traceparent(scope.get("headers", []))
        parsed = parse_traceparent(incoming) if incoming else None
        if parsed:
            active_tp = generate_traceparent(
                trace_id=parsed["trace_id"],
                sampled=parsed["flags"] == "01",
            )
        else:
            active_tp = generate_traceparent()

        token = traceparent_ctx.set(active_tp)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                resp_headers = list(message.get("headers", []))
                if not any(k.lower() == b"traceparent" for k, _ in resp_headers):
                    resp_headers.append((b"traceparent", active_tp.encode("latin-1")))
                message = {**message, "headers": resp_headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            traceparent_ctx.reset(token)


def _try_configure_otel_otlp(app: FastAPI | None, service_name: str, endpoint: str) -> bool:
    """Best-effort OpenTelemetry OTLP SDK setup; returns False if optional packages are absent."""
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)
        if app is not None:
            try:
                from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

                FastAPIInstrumentor.instrument_app(app)
            except ImportError:
                pass
        return True
    except ImportError:
        logger.debug("OpenTelemetry OTLP packages not installed; using lightweight traceparent mode.")
        return False
    except Exception as exc:
        logger.warning("OpenTelemetry OTLP init failed (%s); falling back to no-op mode.", exc)
        return False


def init_tracing(
    app: FastAPI | None,
    service_name: str,
    otlp_endpoint: str | None = None,
) -> TracingHandle:
    """Initialize distributed tracing for a FastAPI service with graceful no-op fallback."""
    endpoint = (
        otlp_endpoint
        if otlp_endpoint is not None
        else os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    )
    if app is not None and not getattr(app.state, "_tracing_initialized", False):
        app.add_middleware(TraceContextMiddleware, service_name=service_name)
        app.state._tracing_initialized = True

    if endpoint and _try_configure_otel_otlp(app, service_name, endpoint):
        return TracingHandle(service_name=service_name, mode="otlp", otlp_endpoint=endpoint, enabled=True)
    return TracingHandle(service_name=service_name, mode="noop", otlp_endpoint=endpoint, enabled=False)

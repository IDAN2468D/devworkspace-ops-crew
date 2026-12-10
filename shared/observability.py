import time
from contextvars import ContextVar
from uuid import uuid4

from fastapi import FastAPI, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from shared.observability_metrics import (  # noqa: F401
    DEFAULT_LATENCY_BUCKETS,
    InMemoryMetricsRegistry,
    _escape_label,
    _format_labels,
)

CORRELATION_ID_HEADER = "X-Correlation-ID"
correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="")


def get_correlation_id() -> str:
    """Return the active request's correlation ID from contextvars."""
    return correlation_id_ctx.get()


class CorrelationAndMetricsMiddleware:
    """Pure ASGI middleware propagating X-Correlation-ID and recording Prometheus HTTP metrics."""

    def __init__(
        self,
        app: ASGIApp,
        service_name: str,
        registry: InMemoryMetricsRegistry,
    ) -> None:
        self.app = app
        self.service_name = service_name
        self.registry = registry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming_id = ""
        for raw_name, raw_value in scope.get("headers", []):
            if raw_name.lower() == b"x-correlation-id":
                incoming_id = raw_value.decode("latin-1").strip()
                break

        corr_id = incoming_id or uuid4().hex
        token = correlation_id_ctx.set(corr_id)

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", "/"))
        start_time = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
                headers = list(message.get("headers", []))
                has_corr_header = any(k.lower() == b"x-correlation-id" for k, _ in headers)
                if not has_corr_header:
                    headers.append((b"x-correlation-id", corr_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = max(0.0, time.perf_counter() - start_time)
            self.registry.observe(
                service=self.service_name,
                method=method,
                path=path,
                status=status_code,
                duration_seconds=duration,
            )
            correlation_id_ctx.reset(token)


def register_observability(app: FastAPI, service_name: str) -> InMemoryMetricsRegistry:
    """Attach correlation/metrics ASGI middleware and expose GET /metrics in Prometheus format."""
    registry = InMemoryMetricsRegistry()
    app.add_middleware(
        CorrelationAndMetricsMiddleware,
        service_name=service_name,
        registry=registry,
    )

    @app.get("/metrics", include_in_schema=False)
    def metrics_endpoint() -> Response:
        return Response(
            content=registry.render_prometheus(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    return registry

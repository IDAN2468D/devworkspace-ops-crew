"""FastAPI entrypoint for webhook_ingestion_service (Phase 19, :8010)."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any, cast

from fastapi import Body, FastAPI, HTTPException, Query, Request, status

from services.webhook_ingestion_service.config import WebhookIngestionSettings, get_webhook_settings
from services.webhook_ingestion_service.dedup import WebhookDedupStore
from services.webhook_ingestion_service.dlq_replay import DLQReplayManager
from services.webhook_ingestion_service.verifiers import (
    SUPPORTED_PROVIDERS,
    extract_delivery_id,
    verify_provider_signature,
    wrap_untrusted_data,
)
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.events_topics import (
    TOPIC_DLQ,
    TOPIC_SRE_INCIDENT_DIAGNOSED,
    TOPIC_WEBHOOK_GITHUB_RECEIVED,
    TOPIC_WEBHOOK_GMAIL_RECEIVED,
    TOPIC_WEBHOOK_RECEIVED,
    TOPIC_WEBHOOK_REJECTED,
)
from shared.observability import register_observability
from shared.rbac import Role, extract_tenant_context
from shared.schemas import DomainEvent
from shared.schemas_phase19 import DLQReplayRequest, WebhookEnvelope, WebhookProvider
from shared.tracing import init_tracing

LEGACY_PROVIDER_TOPICS: dict[str, str] = {
    "github": TOPIC_WEBHOOK_GITHUB_RECEIVED, "gmail": TOPIC_WEBHOOK_GMAIL_RECEIVED,
    "alertmanager": TOPIC_SRE_INCIDENT_DIAGNOSED,
}


def _extract_event_type(provider: str, headers: dict[str, str], payload: dict[str, Any]) -> str:
    lower = {k.lower(): v for k, v in headers.items()}
    if provider == "github":
        return lower.get("x-github-event", "github.event")
    if provider == "gmail":
        return "gmail.pubsub.push"
    if provider == "alertmanager":
        return str(payload.get("status") or "alertmanager.alert")
    return str(payload.get("object") or "whatsapp.webhook") if provider == "whatsapp" else "generic"


async def _process_webhook(
    provider: str, request: Request, cfg: WebhookIngestionSettings, dedup: WebhookDedupStore, bus: KafkaEventBus
) -> dict[str, Any]:
    prov_key = (provider or "").strip().lower()
    if prov_key not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unsupported webhook provider '{provider}'.")
    body = await request.body()
    req_headers = dict(request.headers)
    verification = verify_provider_signature(
        prov_key, body, req_headers,
        secret=cfg.secret_for_provider(prov_key),
        max_skew_seconds=cfg.webhook_replay_window_seconds,
        require_signature=cfg.webhook_require_signature,
        require_timestamp=cfg.webhook_require_timestamp,
    )
    tenant_id = request.headers.get("x-tenant-id", "default").strip() or "default"
    if not verification.valid:
        await bus.publish(
            topic=TOPIC_WEBHOOK_REJECTED, event_type=TOPIC_WEBHOOK_REJECTED,
            payload={"provider": prov_key, "reason": verification.reason, "tenant_id": tenant_id}, key=prov_key,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Webhook signature verification failed: {verification.reason}",
        )
    try:
        payload = json.loads(body.decode("utf-8")) if body else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON payload: {exc}") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Webhook payload must be a JSON object.")

    delivery_id = extract_delivery_id(prov_key, req_headers, payload, body)
    if not await dedup.claim(prov_key, delivery_id, ttl_seconds=cfg.webhook_dedup_ttl_seconds):
        return {"status": "duplicate", "provider": prov_key, "delivery_id": delivery_id, "deduplicated": True}
    safe_headers = {k.lower(): v for k, v in req_headers.items() if k.lower() not in {"authorization", "cookie"}}
    envelope = WebhookEnvelope(
        provider=cast(WebhookProvider, prov_key), delivery_id=delivery_id,
        event_type=_extract_event_type(prov_key, req_headers, payload), tenant_id=tenant_id,
        source_timestamp=verification.timestamp, signature_verified=True, deduplicated=False,
        payload=payload, headers=safe_headers,
        untrusted_payload=wrap_untrusted_data(json.dumps(payload, ensure_ascii=False), source=f"webhook_{prov_key}"),
    )
    domain_event = await bus.publish(
        topic=TOPIC_WEBHOOK_RECEIVED, event_type=TOPIC_WEBHOOK_RECEIVED,
        payload=envelope.model_dump(mode="json"), key=f"{prov_key}:{delivery_id}",
    )
    legacy_topic = LEGACY_PROVIDER_TOPICS.get(prov_key)
    if legacy_topic:
        await bus.publish(
            topic=legacy_topic, event_type=f"webhook.{prov_key}.received",
            payload={"provider": prov_key, "delivery_id": delivery_id, "tenant_id": tenant_id, **payload}, key=delivery_id,
        )
    return {
        "status": "accepted", "provider": prov_key, "delivery_id": delivery_id,
        "deduplicated": False, "event_id": domain_event.event_id, "envelope": envelope.model_dump(mode="json"),
    }


def create_app(
    cfg: WebhookIngestionSettings | None = None, dedup: WebhookDedupStore | None = None,
    bus: KafkaEventBus | None = None, dlq: DLQReplayManager | None = None,
) -> FastAPI:
    """Create a configured webhook_ingestion_service FastAPI application."""
    svc_cfg = cfg or get_webhook_settings()
    svc_bus = bus or KafkaEventBus(
        service_name=svc_cfg.service_name, bootstrap_servers=svc_cfg.kafka_bootstrap_servers, enabled=svc_cfg.kafka_enabled,
    )
    svc_dedup = dedup or WebhookDedupStore(
        redis_url=svc_cfg.redis_url, redis_enabled=svc_cfg.redis_enabled, default_ttl_seconds=svc_cfg.webhook_dedup_ttl_seconds,
    )
    svc_dlq = dlq or DLQReplayManager(svc_bus, audit_service_url=svc_cfg.audit_service_url)

    async def _handle_dlq(_: str, event: DomainEvent) -> None:
        svc_dlq.ingest_from_domain_event(event)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await svc_bus.start_producer()
        await svc_bus.start_consumer(topics=[TOPIC_DLQ], group_id=svc_cfg.webhook_dlq_consumer_group, handler=_handle_dlq)
        try:
            yield
        finally:
            await svc_bus.stop()
            await svc_dedup.close()

    svc_app = FastAPI(
        title="DevWorkspace Webhook Ingestion Service", version="1.0.0",
        description="HMAC-verified, deduplicated webhook ingestion and governed ops.dlq replay (:8010).",
        lifespan=lifespan,
    )
    register_observability(svc_app, svc_cfg.service_name)
    register_error_handlers(svc_app, svc_cfg.service_name)
    init_tracing(svc_app, svc_cfg.service_name)
    svc_app.state.settings, svc_app.state.event_bus = svc_cfg, svc_bus
    svc_app.state.dedup_store, svc_app.state.dlq_manager = svc_dedup, svc_dlq

    @svc_app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "service": svc_cfg.service_name, "status": "ok", "port": svc_cfg.webhook_ingestion_port,
            "dedup_backend": svc_dedup.backend, "kafka_enabled": svc_cfg.kafka_enabled,
            "supported_providers": list(SUPPORTED_PROVIDERS), "replay_window_seconds": svc_cfg.webhook_replay_window_seconds,
        }

    @svc_app.post("/webhooks/{provider}")
    async def ingest_webhook(provider: str, request: Request) -> dict[str, Any]:
        return await _process_webhook(provider, request, svc_cfg, svc_dedup, svc_bus)

    @svc_app.get("/api/v1/webhooks/dlq")
    async def list_dlq(
        provider: str | None = Query(default=None), tenant_id: str | None = Query(default=None),
        include_replayed: bool = Query(default=True), limit: int = Query(default=50, ge=1, le=500),
    ) -> dict[str, Any]:
        records = await svc_dlq.list_events(
            provider=provider, tenant_id=tenant_id, include_replayed=include_replayed, limit=limit,
        )
        return {"topic": TOPIC_DLQ, "count": len(records), "events": [r.model_dump(mode="json") for r in records]}

    @svc_app.post("/api/v1/webhooks/dlq/{event_id}/replay")
    async def replay_dlq(
        event_id: str, request: Request, payload: DLQReplayRequest = Body(default_factory=DLQReplayRequest),
    ) -> dict[str, Any]:
        ctx = extract_tenant_context(request, jwt_secret=svc_cfg.jwt_secret_key or None, jwt_algorithm=svc_cfg.jwt_algorithm)
        if ctx.role is not Role.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{ctx.role.value}' is forbidden; admin role required for DLQ replay.",
            )
        result = await svc_dlq.replay_event(event_id, payload)
        if result.status == "not_found":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DLQ event '{event_id}' not found.")
        if result.status == "already_replayed":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"DLQ event '{event_id}' already replayed.")
        return result.model_dump(mode="json")

    return svc_app


settings = get_webhook_settings()
event_bus = KafkaEventBus(service_name=settings.service_name, bootstrap_servers=settings.kafka_bootstrap_servers, enabled=settings.kafka_enabled)
dedup_store = WebhookDedupStore(redis_url=settings.redis_url, redis_enabled=settings.redis_enabled, default_ttl_seconds=settings.webhook_dedup_ttl_seconds)
dlq_manager = DLQReplayManager(event_bus, audit_service_url=settings.audit_service_url)
app = create_app(cfg=settings, dedup=dedup_store, bus=event_bus, dlq=dlq_manager)

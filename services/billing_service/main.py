"""FastAPI entrypoint for billing_service (Phase 35C, :8014)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from services.billing_service.config import BillingSettings, get_billing_settings
from services.billing_service.entitlements import EntitlementStore
from services.billing_service.webhooks import (
    DEFAULT_WEBHOOK_LEDGER,
    WebhookLedger,
    process_billing_webhook,
)
from shared.auth_utils import decode_jwt_token
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.events_topics_phase35 import TOPIC_SAAS_PLAN_UPDATED, TOPIC_SAAS_QUOTA_BREACHED
from shared.observability import register_observability
from shared.rbac import Role, parse_role
from shared.schemas_phase35_billing import (
    BillingWebhookEvent,
    PlanOverrideDraftRequest,
    QuotaCheckRequest,
)
from shared.tracing import init_tracing

logger = logging.getLogger(__name__)


def _resolve_tenant(request: Request, explicit: str | None = None) -> str:
    hdr = request.headers.get("x-tenant-id", "").strip()
    return hdr or (explicit or "").strip() or "default"


def _authorize_admin(request: Request, cfg: BillingSettings) -> None:
    if not cfg.auth_required:
        hdr_role = request.headers.get("x-role", "").strip()
        if parse_role(hdr_role, default=Role.VIEWER) is not Role.ADMIN:
            raise HTTPException(status_code=403, detail="Admin role required for plan override")
        return
    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Bearer JWT required for plan override")
    claims = decode_jwt_token(auth_header[7:].strip(), cfg.jwt_secret_key, cfg.jwt_algorithm)
    if parse_role(claims.get("role"), default=Role.VIEWER) is not Role.ADMIN:
        raise HTTPException(status_code=403, detail="Admin role required for plan override")


async def _publish_safe(bus: KafkaEventBus, topic: str, payload: dict[str, Any], key: str) -> None:
    try:
        await bus.publish(topic, topic, payload, key=key)
    except Exception as exc:
        logger.warning("Billing Kafka publish skipped for %s: %s", topic, exc)


def create_app(
    cfg: BillingSettings | None = None,
    bus: KafkaEventBus | None = None,
    store: EntitlementStore | None = None,
    ledger: WebhookLedger | None = None,
) -> FastAPI:
    """Create a configured billing_service FastAPI application."""
    svc_cfg = cfg or get_billing_settings()
    svc_bus = bus or KafkaEventBus(
        service_name=svc_cfg.service_name,
        bootstrap_servers=svc_cfg.kafka_bootstrap_servers,
        enabled=svc_cfg.kafka_enabled,
    )
    ent_store = store or EntitlementStore(limits_resolver=svc_cfg.tier_limits)
    w_ledger = ledger or DEFAULT_WEBHOOK_LEDGER

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await svc_bus.start_producer()
        try:
            yield
        finally:
            await svc_bus.stop()

    svc_app = FastAPI(
        title="DevWorkspace SaaS Billing & Entitlements Service",
        version="1.0.0",
        description="Per-tenant plan tiers, MCP/token quota enforcement, and signed webhooks (:8014).",
        lifespan=lifespan,
    )
    register_observability(svc_app, svc_cfg.service_name)
    register_error_handlers(svc_app, svc_cfg.service_name)
    init_tracing(svc_app, svc_cfg.service_name)
    svc_app.state.settings, svc_app.state.event_bus = svc_cfg, svc_bus
    svc_app.state.entitlement_store, svc_app.state.webhook_ledger = ent_store, w_ledger

    @svc_app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "service": svc_cfg.service_name,
            "status": "ok",
            "port": svc_cfg.billing_service_port,
            "require_signature": svc_cfg.billing_require_signature,
            "kafka_enabled": svc_cfg.kafka_enabled,
        }

    @svc_app.get("/api/v1/billing/status")
    def billing_status(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        tenant = _resolve_tenant(request, tenant_id)
        return ent_store.get_status(tenant_id=tenant).model_dump(mode="json")

    @svc_app.get("/api/v1/billing/usage")
    def billing_usage(request: Request, tenant_id: str | None = None, period: str | None = None) -> dict[str, Any]:
        tenant = _resolve_tenant(request, tenant_id)
        return ent_store.get_usage(tenant_id=tenant, period=period)

    @svc_app.post("/api/v1/billing/check-quota")
    async def billing_check_quota(req: QuotaCheckRequest, request: Request) -> Any:
        tenant = _resolve_tenant(request, req.tenant_id)
        res = ent_store.check_and_consume_quota(req.model_copy(update={"tenant_id": tenant}))
        if not res.allowed:
            await _publish_safe(svc_bus, TOPIC_SAAS_QUOTA_BREACHED, res.model_dump(mode="json"), key=tenant)
            return JSONResponse(status_code=429, content=res.model_dump(mode="json"))
        return res.model_dump(mode="json")

    @svc_app.post("/api/v1/billing/override")
    async def billing_override(req: PlanOverrideDraftRequest, request: Request) -> dict[str, Any]:
        _authorize_admin(request, svc_cfg)
        tenant = _resolve_tenant(request, req.tenant_id)
        ent = ent_store.apply_plan_override(req.model_copy(update={"tenant_id": tenant}))
        await _publish_safe(
            svc_bus, TOPIC_SAAS_PLAN_UPDATED,
            {"tenant_id": tenant, "plan_tier": ent.plan_tier, "reason": req.reason[:120], "source": "override"},
            key=tenant,
        )
        return {"ok": True, **ent.model_dump(mode="json")}

    @svc_app.post("/api/v1/billing/webhook")
    async def billing_webhook(request: Request) -> Any:
        raw_body = await request.body()
        sig = (
            request.headers.get("x-billing-signature")
            or request.headers.get("x-hub-signature-256")
            or request.headers.get("stripe-signature")
            or ""
        )
        try:
            event = BillingWebhookEvent.model_validate_json(raw_body)
        except Exception as exc:
            return JSONResponse(
                status_code=422,
                content={"ok": False, "error_code": "INVALID_PAYLOAD", "detail": str(exc)[:200]},
            )
        result = await process_billing_webhook(raw_body, sig, event, ent_store, svc_cfg, w_ledger, svc_bus)
        return JSONResponse(status_code=result.status_code, content=result.model_dump(mode="json"))

    return svc_app


settings = get_billing_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)
app = create_app(cfg=settings, bus=event_bus)

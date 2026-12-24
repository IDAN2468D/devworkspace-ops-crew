"""FastAPI entrypoint for israel_lifeops_service (Phase 23 + Phase 27 Bills Radar, :8013)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from services.israel_lifeops_service.bills_radar import (
    DEFAULT_BILLS_STORE,
    BillNotFoundError,
    BillsRadarStore,
)
from services.israel_lifeops_service.config import (
    IsraelLifeOpsSettings,
    get_israel_lifeops_settings,
)
from services.israel_lifeops_service.dining_ontopo import find_restaurant_tables
from services.israel_lifeops_service.packages_il import track_package
from services.israel_lifeops_service.prices_il import compare_grocery_prices
from services.israel_lifeops_service.transit_gtfs import get_next_departures
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.observability import register_observability
from shared.schemas_israel_bills import ILBillIngestRequest, ILDisputeDraftRequest
from shared.schemas_phase23 import (
    ILDiningSearchRequest,
    ILGroceryCompareRequest,
    ILPackageTrackRequest,
    ILTransitRequest,
)
from shared.tracing import init_tracing


def create_app(
    cfg: IsraelLifeOpsSettings | None = None,
    bus: KafkaEventBus | None = None,
    bills_store: BillsRadarStore | None = None,
) -> FastAPI:
    """Create a configured israel_lifeops_service FastAPI application."""
    svc_cfg = cfg or get_israel_lifeops_settings()
    svc_bus = bus or KafkaEventBus(
        service_name=svc_cfg.service_name,
        bootstrap_servers=svc_cfg.kafka_bootstrap_servers,
        enabled=svc_cfg.kafka_enabled,
    )
    store = bills_store or DEFAULT_BILLS_STORE

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await svc_bus.start_producer()
        try:
            yield
        finally:
            await svc_bus.stop()

    svc_app = FastAPI(
        title="DevWorkspace Israel Life-Ops Service",
        version="1.1.0",
        description="Israeli transit, packages, Ontopo, groceries & Smart Bills/Gov Radar (:8013).",
        lifespan=lifespan,
    )
    register_observability(svc_app, svc_cfg.service_name)
    register_error_handlers(svc_app, svc_cfg.service_name)
    init_tracing(svc_app, svc_cfg.service_name)
    svc_app.state.settings, svc_app.state.event_bus = svc_cfg, svc_bus
    svc_app.state.bills_store = store

    @svc_app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "service": svc_cfg.service_name,
            "status": "ok",
            "port": svc_cfg.israel_lifeops_port,
            "default_city": svc_cfg.il_default_city,
            "offline_fallback": svc_cfg.il_lifeops_offline_fallback,
            "http_timeout_seconds": svc_cfg.il_http_timeout_seconds,
            "read_only": True,
            "kafka_enabled": svc_cfg.kafka_enabled,
        }

    @svc_app.post("/api/v1/il/transit")
    def il_transit(req: ILTransitRequest) -> dict[str, Any]:
        return get_next_departures(req, svc_cfg)

    @svc_app.post("/api/v1/il/packages")
    def il_packages(req: ILPackageTrackRequest) -> dict[str, Any]:
        return track_package(req, svc_cfg)

    @svc_app.post("/api/v1/il/dining")
    def il_dining(req: ILDiningSearchRequest) -> dict[str, Any]:
        return find_restaurant_tables(req, svc_cfg)

    @svc_app.post("/api/v1/il/prices")
    def il_prices(req: ILGroceryCompareRequest) -> dict[str, Any]:
        return compare_grocery_prices(req, svc_cfg)

    @svc_app.post("/api/v1/il/bills/ingest")
    async def il_bills_ingest(req: ILBillIngestRequest) -> Any:
        try:
            result = store.ingest(req)
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"ok": False, "error_code": "INVALID_BILL", "detail": str(exc)})
        events = result.pop("events", [])
        for topic, payload in events:
            await svc_bus.publish(topic, topic, payload, key=req.tenant_id)
        return result

    @svc_app.get("/api/v1/il/bills/radar")
    async def il_bills_radar(tenant_id: str = "default") -> dict[str, Any]:
        summary, events = store.radar(tenant_id=tenant_id)
        for topic, payload in events:
            await svc_bus.publish(topic, topic, payload, key=tenant_id)
        return summary.model_dump(mode="json")

    @svc_app.post("/api/v1/il/bills/draft-dispute")
    def il_bills_draft_dispute(req: ILDisputeDraftRequest) -> Any:
        try:
            return store.draft_dispute(req).model_dump(mode="json")
        except BillNotFoundError as exc:
            return JSONResponse(status_code=404, content={"ok": False, "error_code": "BILL_NOT_FOUND", "detail": str(exc)})

    return svc_app


settings = get_israel_lifeops_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)
app = create_app(cfg=settings, bus=event_bus)

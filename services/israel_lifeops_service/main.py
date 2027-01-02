"""FastAPI entrypoint for israel_lifeops_service (Phase 23 + Phase 27 Bills Radar, :8013)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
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
from services.israel_lifeops_service.deals_il import search_deals
from services.israel_lifeops_service.deals_v2_router import create_deals_v2_router
from services.israel_lifeops_service.deals_watchlist import (
    DEFAULT_WATCHLIST_STORE,
    DealsWatchlistStore,
)
from services.israel_lifeops_service.dining_ontopo import find_restaurant_tables
from services.israel_lifeops_service.packages_il import track_package
from services.israel_lifeops_service.phase35_router import create_phase35_router
from services.israel_lifeops_service.prices_il import compare_grocery_prices
from services.israel_lifeops_service.shelters_router import create_shelters_router
from services.israel_lifeops_service.transit_gtfs import get_next_departures
from shared.auth_utils import decode_jwt_token
from shared.errors import register_error_handlers
from shared.events import KafkaEventBus
from shared.observability import register_observability
from shared.rbac import Role, parse_role
from shared.schemas_deals_il import DealsSearchRequest, PriceWatchCreateRequest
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
    watchlist_store: DealsWatchlistStore | None = None,
) -> FastAPI:
    """Create a configured israel_lifeops_service FastAPI application."""
    svc_cfg = cfg or get_israel_lifeops_settings()
    svc_bus = bus or KafkaEventBus(
        service_name=svc_cfg.service_name,
        bootstrap_servers=svc_cfg.kafka_bootstrap_servers,
        enabled=svc_cfg.kafka_enabled,
    )
    store, w_store = bills_store or DEFAULT_BILLS_STORE, watchlist_store or DEFAULT_WATCHLIST_STORE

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
    svc_app.state.bills_store, svc_app.state.watchlist_store = store, w_store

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

    def _authorize_bills(request: Request, requested_tenant: str) -> str:
        target = (requested_tenant or "default").strip()
        if not (svc_cfg.auth_required or svc_cfg.il_bills_auth_required):
            return target
        auth_header = request.headers.get("authorization", "")
        if not auth_header.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Bearer JWT required for bills endpoints")
        claims = decode_jwt_token(auth_header[7:].strip(), svc_cfg.jwt_secret_key, svc_cfg.jwt_algorithm)
        role = parse_role(claims.get("role"), default=Role.VIEWER)
        if role is Role.VIEWER:
            raise HTTPException(status_code=403, detail="Role 'viewer' is forbidden from bills endpoints")
        token_tenant = str(claims.get("tenant_id") or "").strip()
        if not token_tenant or target != token_tenant:
            raise HTTPException(status_code=403, detail="Cross-tenant access denied for bills endpoints")
        return token_tenant

    @svc_app.post("/api/v1/il/bills/ingest")
    async def il_bills_ingest(req: ILBillIngestRequest, request: Request) -> Any:
        tenant = _authorize_bills(request, req.tenant_id)
        try:
            result = store.ingest(req.model_copy(update={"tenant_id": tenant}))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"ok": False, "error_code": "INVALID_BILL", "detail": str(exc)})
        events = result.pop("events", [])
        for topic, payload in events:
            await svc_bus.publish(topic, topic, payload, key=tenant)
        return result

    @svc_app.get("/api/v1/il/bills/radar")
    async def il_bills_radar(request: Request, tenant_id: str = "default") -> dict[str, Any]:
        tenant = _authorize_bills(request, tenant_id)
        summary, events = store.radar(tenant_id=tenant)
        for topic, payload in events:
            await svc_bus.publish(topic, topic, payload, key=tenant)
        return summary.model_dump(mode="json")

    @svc_app.post("/api/v1/il/bills/draft-dispute")
    def il_bills_draft_dispute(req: ILDisputeDraftRequest, request: Request) -> Any:
        tenant = _authorize_bills(request, req.tenant_id)
        try:
            return store.draft_dispute(req.model_copy(update={"tenant_id": tenant})).model_dump(mode="json")
        except BillNotFoundError as exc:
            return JSONResponse(status_code=404, content={"ok": False, "error_code": "BILL_NOT_FOUND", "detail": str(exc)})

    def _resolve_tenant(request: Request, explicit: str | None = None) -> str:
        hdr = request.headers.get("x-tenant-id", "").strip()
        return hdr or (explicit or "").strip() or "default"

    @svc_app.post("/api/v1/il/deals/search")
    async def il_deals_search(req: DealsSearchRequest, request: Request) -> dict[str, Any]:
        tenant = _resolve_tenant(request, req.tenant_id)
        resp = await search_deals(req.model_copy(update={"tenant_id": tenant}), svc_cfg)
        return resp.model_dump(mode="json")

    @svc_app.post("/api/v1/il/deals/watches")
    def il_deals_add_watch(req: PriceWatchCreateRequest, request: Request) -> dict[str, Any]:
        tenant = _resolve_tenant(request, req.tenant_id)
        return w_store.add_watch(req.model_copy(update={"tenant_id": tenant})).model_dump(mode="json")

    @svc_app.get("/api/v1/il/deals/watches")
    def il_deals_list_watches(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        tenant = _resolve_tenant(request, tenant_id)
        watches = w_store.list_watches(tenant_id=tenant)
        return {"ok": True, "tenant_id": tenant, "watches": [w.model_dump(mode="json") for w in watches], "count": len(watches)}

    @svc_app.delete("/api/v1/il/deals/watches/{watch_id}")
    def il_deals_remove_watch(watch_id: str, request: Request, tenant_id: str | None = None) -> Any:
        tenant = _resolve_tenant(request, tenant_id)
        if not w_store.remove_watch(watch_id, tenant_id=tenant):
            return JSONResponse(status_code=404, content={"ok": False, "error_code": "WATCH_NOT_FOUND", "detail": watch_id})
        return {"ok": True, "watch_id": watch_id, "tenant_id": tenant, "removed": True}

    svc_app.include_router(create_deals_v2_router(svc_cfg))
    svc_app.include_router(create_phase35_router(svc_cfg, svc_bus))
    svc_app.include_router(create_shelters_router(svc_cfg))
    return svc_app


settings = get_israel_lifeops_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)
app = create_app(cfg=settings, bus=event_bus)

"""FastAPI router for Phase 35B/35D Israel Life-Ops endpoints (/api/v1/il/travel & /vehicle)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from services.israel_lifeops_service.config import IsraelLifeOpsSettings
from services.israel_lifeops_service.travel_tlv_radar import (
    DEFAULT_TRAVEL_STORE,
    TLVTravelWatchStore,
    build_packing_checklist,
    search_tlv_deals,
)
from services.israel_lifeops_service.vehicle_ev_ops import (
    DEFAULT_VEHICLE_STORE,
    VehicleOpsStore,
    compare_insurance_renewal,
)
from shared.events import KafkaEventBus
from shared.events_topics_phase35 import TOPIC_TRAVEL_TLV_PRICE_DROP, TOPIC_VEHICLE_RENEWAL_ALERT
from shared.schemas_phase35_travel import TLVPackingListRequest, TLVSearchRequest
from shared.schemas_phase35_vehicle import EnergyType, InsuranceComparisonRequest, VehicleRecord

logger = logging.getLogger(__name__)


class TLVWatchCreateBody(BaseModel):
    destination: str = Field(..., min_length=2, max_length=64)
    target_ils: float = Field(..., gt=0.0, allow_inf_nan=False)
    origin: str = Field(default="TLV", min_length=3, max_length=8)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


class VehicleEnergyLogBody(BaseModel):
    distance_km: float = Field(..., gt=0.0, allow_inf_nan=False)
    energy_cost_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    vehicle_id: str = Field(default="default", max_length=64)
    energy_type: EnergyType = "ev"
    kwh_or_liters: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


def _tenant(request: Request, explicit: str | None = None) -> str:
    return request.headers.get("x-tenant-id", "").strip() or (explicit or "").strip() or "default"


async def _publish_safe(bus: KafkaEventBus | None, topic: str, payload: dict[str, Any], key: str) -> None:
    if bus is None:
        return
    try:
        await bus.publish(topic, topic, payload, key=key)
    except Exception as exc:
        logger.warning("LifeOps Phase 35 Kafka emit skipped (%s): %s", topic, exc)


def create_phase35_router(
    cfg: IsraelLifeOpsSettings,
    bus: KafkaEventBus | None = None,
    travel_store: TLVTravelWatchStore | None = None,
    vehicle_store: VehicleOpsStore | None = None,
) -> APIRouter:
    """Build APIRouter mounting Phase 35B travel and Phase 35D vehicle endpoints."""
    router = APIRouter(prefix="/api/v1/il", tags=["lifeops-phase35"])
    t_store = travel_store or DEFAULT_TRAVEL_STORE
    v_store = vehicle_store or DEFAULT_VEHICLE_STORE

    @router.post("/travel/search")
    async def il_travel_search(req: TLVSearchRequest, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, req.tenant_id)
        fx = req.fx_rate or cfg.il_fx_usd_to_ils
        res = search_tlv_deals(
            req.destination, base_usd=req.base_usd, baggage_usd=req.baggage_usd, fx_rate=fx,
            origin=req.origin, target_ils=req.target_ils, tenant_id=tenant, store=t_store,
        )
        if res.price_drop_alert:
            await _publish_safe(
                bus, TOPIC_TRAVEL_TLV_PRICE_DROP,
                {"tenant_id": tenant, "destination": res.destination, "total_ils": res.total_ils}, key=tenant,
            )
        return res.model_dump(mode="json")

    @router.post("/travel/watches")
    def il_travel_add_watch(body: TLVWatchCreateBody, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, body.tenant_id)
        watch = t_store.add_watch(body.destination, body.target_ils, tenant_id=tenant, origin=body.origin)
        return {"ok": True, **watch.model_dump(mode="json")}

    @router.get("/travel/watches")
    def il_travel_list_watches(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        tenant = _tenant(request, tenant_id)
        watches = t_store.list_watches(tenant_id=tenant)
        return {"ok": True, "tenant_id": tenant, "watches": [w.model_dump(mode="json") for w in watches],
                "count": len(watches), "read_only": True, "auto_booking": False}

    @router.delete("/travel/watches/{watch_id}")
    def il_travel_remove_watch(watch_id: str, request: Request, tenant_id: str | None = None) -> Any:
        tenant = _tenant(request, tenant_id)
        if not t_store.remove_watch(watch_id, tenant_id=tenant):
            return JSONResponse(status_code=404, content={"ok": False, "error_code": "WATCH_NOT_FOUND", "detail": watch_id})
        return {"ok": True, "watch_id": watch_id, "tenant_id": tenant, "removed": True}

    @router.post("/travel/packing-list")
    def il_travel_packing_list(req: TLVPackingListRequest, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, req.tenant_id)
        return build_packing_checklist(req.destination, req.days, req.season, tenant_id=tenant).model_dump(mode="json")

    @router.get("/vehicle/status")
    async def il_vehicle_status(request: Request, tenant_id: str | None = None) -> dict[str, Any]:
        tenant = _tenant(request, tenant_id)
        status = v_store.get_status(tenant_id=tenant)
        for alert in status["renewal_alerts"]:
            await _publish_safe(bus, TOPIC_VEHICLE_RENEWAL_ALERT, alert, key=tenant)
        return status

    @router.post("/vehicle/profile")
    def il_vehicle_upsert(rec: VehicleRecord, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, rec.tenant_id)
        saved = v_store.upsert_vehicle(rec.model_copy(update={"tenant_id": tenant}))
        return {"ok": True, **saved.model_dump(mode="json")}

    @router.post("/vehicle/energy-log")
    def il_vehicle_energy_log(body: VehicleEnergyLogBody, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, body.tenant_id)
        entry = v_store.log_energy_session(
            body.distance_km, body.energy_cost_ils, tenant_id=tenant,
            vehicle_id=body.vehicle_id, energy_type=body.energy_type, kwh_or_liters=body.kwh_or_liters,
        )
        return {"ok": True, **entry.model_dump(mode="json")}

    @router.post("/vehicle/insurance-compare")
    def il_vehicle_insurance_compare(req: InsuranceComparisonRequest, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, req.tenant_id)
        return compare_insurance_renewal(
            req.previous_ils, req.renewal_ils, insurer=req.insurer, quote_text=req.quote_text,
            tenant_id=tenant, hike_threshold_pct=req.hike_threshold_pct,
        ).model_dump(mode="json")

    return router

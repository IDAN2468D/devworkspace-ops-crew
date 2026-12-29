"""Phase 40 AI-Native CRM Core FastAPI microservice (:8015)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from services.crm_service.config import get_crm_settings
from services.crm_service.store import CRMStore
from shared.events import KafkaEventBus
from shared.events_topics import (
    TOPIC_CRM_ACTIVITY_LOGGED,
    TOPIC_CRM_DEAL_STAGE_CHANGED,
    TOPIC_CRM_LEAD_CREATED,
)
from shared.schemas_phase40_crm import ActivityType, CRMOpsError, redact_crm_pii

settings = get_crm_settings()
store = CRMStore(database_url=settings.crm_database_url, seed_demo=settings.crm_seed_demo)
event_bus = KafkaEventBus(service_name=settings.service_name, bootstrap_servers=settings.kafka_bootstrap_servers, enabled=settings.kafka_enabled)


def _tenant(x_tenant_id: str | None) -> str:
    return (x_tenant_id or "default").strip() or "default"


async def _publish(topic: str, key: str, payload: dict[str, Any]) -> None:
    try:
        await event_bus.publish(topic=topic, event_type=topic, key=key, payload=payload)
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await event_bus.start_producer()
    try:
        yield
    finally:
        await event_bus.stop()


app = FastAPI(title="DevWorkspace AI-Native CRM Core Service", version="1.0.0", lifespan=lifespan)


@app.exception_handler(CRMOpsError)
async def _handle_crm_error(_req: Any, exc: CRMOpsError) -> JSONResponse:
    safe_msg, _ = redact_crm_pii(str(exc))
    return JSONResponse(status_code=exc.status_code, content={"error_code": exc.code, "detail": safe_msg})


class LeadCreateBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=200); company_name: str = Field(default="", max_length=200)  # noqa: E702
    email: str = Field(default="", max_length=200); phone: str = Field(default="", max_length=64)  # noqa: E702
    source: str = Field(default="inbound", max_length=80); estimated_value: float = Field(default=0.0, ge=0)  # noqa: E702
    currency: str = Field(default="ILS", max_length=8); notes: str = Field(default="", max_length=4000)  # noqa: E702


class DealCreateBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=240); company_name: str = Field(default="", max_length=200)  # noqa: E702
    stage: str = "new"; value: float = Field(default=0.0, ge=0); currency: str = Field(default="ILS", max_length=8)  # noqa: E702
    owner: str = Field(default="sales-team", max_length=120); notes: str = Field(default="", max_length=4000)  # noqa: E702


class DealStagePatchBody(BaseModel):
    stage: str; note: str = Field(default="", max_length=2000); actor: str = Field(default="system", max_length=120)  # noqa: E702


class ActivityCreateBody(BaseModel):
    entity_type: str = "deal"; entity_id: str = Field(..., min_length=1, max_length=128)  # noqa: E702
    activity_type: ActivityType = "note"; summary: str = Field(..., min_length=1, max_length=4000)  # noqa: E702
    actor: str = Field(default="system", max_length=120)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"service": settings.service_name, "status": "ok", "port": settings.crm_service_port, "storage_backend": "postgresql" if store._use_pg else "memory", "kafka_enabled": settings.kafka_enabled}


@app.get("/api/v1/crm/pipeline")
def get_pipeline(x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    return store.get_pipeline(_tenant(x_tenant_id)).model_dump(mode="json")


@app.get("/api/v1/crm/leads")
def list_leads(status: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200), x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    tid = _tenant(x_tenant_id)
    items = [lead.model_dump(mode="json") for lead in store.list_leads(tid, status=status, limit=limit)]
    return {"tenant_id": tid, "count": len(items), "leads": items}


@app.post("/api/v1/crm/leads", status_code=201)
async def create_lead(body: LeadCreateBody, x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    lead = store.create_lead(_tenant(x_tenant_id), body.model_dump())
    data = lead.model_dump(mode="json")
    await _publish(TOPIC_CRM_LEAD_CREATED, lead.lead_id, data)
    return data


@app.get("/api/v1/crm/leads/{lead_id}")
def get_lead(lead_id: str, x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    return store.get_lead(_tenant(x_tenant_id), lead_id).model_dump(mode="json")


@app.get("/api/v1/crm/deals")
def list_deals(stage: str | None = Query(default=None), limit: int = Query(default=100, ge=1, le=200), x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    tid = _tenant(x_tenant_id)
    items = [d.model_dump(mode="json") for d in store.list_deals(tid, stage=stage, limit=limit)]
    return {"tenant_id": tid, "count": len(items), "deals": items}


@app.post("/api/v1/crm/deals", status_code=201)
def create_deal(body: DealCreateBody, x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    return store.create_deal(_tenant(x_tenant_id), body.model_dump()).model_dump(mode="json")


@app.get("/api/v1/crm/deals/{deal_id}")
def get_deal(deal_id: str, x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    return store.get_deal(_tenant(x_tenant_id), deal_id).model_dump(mode="json")


@app.patch("/api/v1/crm/deals/{deal_id}")
async def patch_deal_stage(deal_id: str, body: DealStagePatchBody, x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    deal, activity = store.transition_deal_stage(_tenant(x_tenant_id), deal_id, body.stage, actor=body.actor, note=body.note)
    out = {"deal": deal.model_dump(mode="json"), "activity": activity.model_dump(mode="json")}
    await _publish(TOPIC_CRM_DEAL_STAGE_CHANGED, deal.deal_id, out)
    await _publish(TOPIC_CRM_ACTIVITY_LOGGED, activity.activity_id, out["activity"])
    return out


@app.get("/api/v1/crm/timeline")
def get_timeline(entity_id: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200), x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    tid = _tenant(x_tenant_id)
    items = [a.model_dump(mode="json") for a in store.list_timeline(tid, entity_id=entity_id, limit=limit)]
    return {"tenant_id": tid, "count": len(items), "activities": items}


@app.post("/api/v1/crm/timeline", status_code=201)
async def post_activity(body: ActivityCreateBody, x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    if body.entity_type not in ("lead", "deal", "company", "contact"):
        raise HTTPException(status_code=400, detail="Unsupported entity_type")
    act = store.add_activity(_tenant(x_tenant_id), body.model_dump())
    data = act.model_dump(mode="json")
    await _publish(TOPIC_CRM_ACTIVITY_LOGGED, act.activity_id, data)
    return data


@app.get("/api/v1/crm/search")
def search_crm(q: str = Query(default=""), limit: int = Query(default=30, ge=1, le=100), x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> dict[str, Any]:
    return store.search(_tenant(x_tenant_id), q, limit=limit)

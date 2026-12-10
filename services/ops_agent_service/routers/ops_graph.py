"""Sessions, preferences, learnings, knowledge graph, and SRE investigation endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from services.ops_agent_service.agents_sre import IncidentSREAgent
from shared.events import TOPIC_SRE_INCIDENT_DIAGNOSED
from shared.schemas_phase7 import (
    AlertmanagerWebhookPayload,
    GraphNeighborsResponse,
    IncidentDiagnosis,
    LearningDomain,
)

router = APIRouter()


class FeedbackRequest(BaseModel):
    action_type: str = Field(default="general", description="סוג הפעולה שעליה ניתן הפידבק")
    status: str = Field(default="feedback", description="סטטוס (approved / rejected / feedback)")
    summary: str = Field(default="", description="תיאור קצר של הפעולה או ההעדפה")
    note: str = Field(default="", description="הערת העדפה מהמשתמש")


@router.get("/api/v1/ops/sessions/{session_id}")
def get_session_history(
    session_id: str,
    limit: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    from services.ops_agent_service import main as ops_main

    turns = ops_main.memory_store.get_history(session_id, limit=limit)
    return {"session_id": session_id, "turns": turns}


@router.delete("/api/v1/ops/sessions/{session_id}")
def delete_session_history(session_id: str) -> dict[str, Any]:
    from services.ops_agent_service import main as ops_main

    existed = ops_main.memory_store.clear_session(session_id)
    return {"session_id": session_id, "cleared": True, "existed": existed}


@router.get("/api/v1/ops/preferences")
def get_learned_preferences(
    limit: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    from services.ops_agent_service import main as ops_main

    preferences = ops_main.memory_store.get_preferences(limit=limit)
    return {"preferences": preferences}


@router.post("/api/v1/ops/feedback")
def record_manual_feedback(req: FeedbackRequest) -> dict[str, Any]:
    from services.ops_agent_service import main as ops_main

    entry = ops_main.memory_store.record_hitl_decision(
        action_type=req.action_type,
        status=req.status,
        summary=req.summary,
        note=req.note,
    )
    return {"recorded": True, "preference": entry}


@router.get("/api/v1/ops/learnings")
def get_approved_learnings(
    request: Request,
    domain: LearningDomain | None = Query(default=None),
    tenant_id: str | None = Query(default=None),
    q: str = Query(default=""),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    from services.ops_agent_service import main as ops_main

    store = ops_main.learned_memory_store
    resolved_tenant = (tenant_id or request.headers.get("x-tenant-id") or "default").strip() or "default"
    items = (
        store.search_learnings(q, domain=domain, tenant_id=resolved_tenant, top_k=limit)
        if q.strip()
        else store.list_learnings(domain=domain, tenant_id=resolved_tenant, limit=limit)
    )
    return {
        "tenant_id": resolved_tenant,
        "domain": domain,
        "backend": store.backend,
        "learnings": [item.model_dump(mode="json") for item in items],
    }


@router.get("/api/v1/ops/graph/neighbors", response_model=GraphNeighborsResponse)
def get_graph_neighbors(
    entity: str = Query(..., min_length=1),
    as_of: datetime | None = Query(default=None),
) -> GraphNeighborsResponse:
    from services.ops_agent_service import main as ops_main

    return ops_main.knowledge_graph.get_neighbors(entity, as_of=as_of)


@router.post("/api/v1/ops/sre/investigate", response_model=IncidentDiagnosis)
async def investigate_sre_incident(
    payload: AlertmanagerWebhookPayload,
    request: Request,
    queue_hitl: bool = Query(default=True),
) -> IncidentDiagnosis:
    from services.ops_agent_service import main as ops_main

    tenant_id = (request.headers.get("x-tenant-id") or "default").strip() or "default"
    diagnosis = IncidentSREAgent(memory_store=ops_main.learned_memory_store).investigate(
        payload,
        tenant_id=tenant_id,
        queue_hitl=queue_hitl,
    )
    await ops_main.event_bus.publish(
        topic=TOPIC_SRE_INCIDENT_DIAGNOSED,
        event_type=TOPIC_SRE_INCIDENT_DIAGNOSED,
        payload=diagnosis.model_dump(mode="json"),
    )
    return diagnosis

"""HITL Batch Approve router: LOW-risk-only batch approval with strict tenant isolation."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Body, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from services.hitl_service.db import PendingActionModel
from services.hitl_service.policy_engine import RiskLevel
from services.hitl_service.routers.helpers import (
    execute_action_handler_async,
    expire_record_if_stale,
    publish_expired_events,
    resolve_tenant,
)
from services.hitl_service.schemas import HITLActionResponse, HITLActionStatus
from shared.events import TOPIC_HITL_ACTION_DECIDED

router = APIRouter()


class BatchApproveRequest(BaseModel):
    action_ids: list[str] | None = None
    tenant_id: str | None = None
    note: str = "Batch approved (LOW risk)"
    max_count: int = Field(default=50, ge=1, le=200)


class BatchApproveResponse(BaseModel):
    tenant_id: str
    approved_count: int
    skipped_count: int
    approved_ids: list[str] = Field(default_factory=list)
    skipped: list[dict[str, str]] = Field(default_factory=list)


@router.post("/hitl/actions/batch-approve", response_model=BatchApproveResponse)
async def batch_approve_low_actions(
    req: BatchApproveRequest = Body(default_factory=BatchApproveRequest),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> BatchApproveResponse:
    """Approve pending LOW-risk actions for the caller's tenant only."""
    from services.hitl_service import main as hitl_main

    tenant_id = resolve_tenant(x_tenant_id, req.tenant_id)
    now = datetime.now(UTC)
    approved_actions: list[HITLActionResponse] = []
    expired_actions: list[HITLActionResponse] = []
    skipped: list[dict[str, str]] = []

    with hitl_main.get_hitl_session() as session:
        if req.action_ids:
            records_to_check: list[tuple[str, PendingActionModel | None]] = [
                (aid, session.get(PendingActionModel, aid)) for aid in req.action_ids[: req.max_count]
            ]
        else:
            stmt = (
                select(PendingActionModel)
                .where(
                    PendingActionModel.tenant_id == tenant_id,
                    PendingActionModel.status == HITLActionStatus.PENDING.value,
                )
                .order_by(PendingActionModel.created_at.asc())
                .limit(req.max_count)
            )
            records_to_check = [(rec.action_id, rec) for rec in session.scalars(stmt).all()]

        for aid, record in records_to_check:
            if record is None:
                skipped.append({"action_id": aid, "reason": "not_found"})
                continue
            if record.tenant_id != tenant_id:
                skipped.append({"action_id": aid, "reason": "tenant_mismatch"})
                continue
            if expire_record_if_stale(record, now):
                expired_actions.append(HITLActionResponse.model_validate(record))
                skipped.append({"action_id": aid, "reason": "expired"})
                continue
            if record.status != HITLActionStatus.PENDING.value:
                skipped.append({"action_id": aid, "reason": f"status_{record.status}"})
                continue
            if str(record.risk_level).strip().upper() != RiskLevel.LOW.value:
                skipped.append({"action_id": aid, "reason": "risk_level_not_low"})
                continue

            record.decision_note = req.note
            record.updated_at = now
            try:
                await execute_action_handler_async(record, aid, session)
            except HTTPException as exc:
                skipped.append({"action_id": aid, "reason": f"execution_error:{exc.status_code}"})
                continue
            approved_actions.append(HITLActionResponse.model_validate(record))

        session.commit()

    if expired_actions:
        await publish_expired_events(expired_actions)

    for action in approved_actions:
        await hitl_main.event_bus.publish(
            topic=TOPIC_HITL_ACTION_DECIDED,
            event_type="hitl.action.decided",
            key=action.action_id,
            payload=action.model_dump(mode="json"),
        )

    return BatchApproveResponse(
        tenant_id=tenant_id,
        approved_count=len(approved_actions),
        skipped_count=len(skipped),
        approved_ids=[a.action_id for a in approved_actions],
        skipped=skipped,
    )

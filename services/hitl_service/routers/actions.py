from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException
from sqlalchemy import select

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.db import PendingActionModel
from services.hitl_service.handlers import build_dry_run_preview
from services.hitl_service.policy_engine import policy_engine
from services.hitl_service.routers.helpers import (
    commit_or_return_duplicate,
    execute_action_handler_async,
    expire_record_if_stale,
    find_existing_by_idempotency,
    publish_expired_events,
    resolve_idempotency_key,
    resolve_tenant,
)
from services.hitl_service.routers.lifecycle import (
    decide_action,
    edit_pending_action,
    undo_action,
)
from services.hitl_service.routers.lifecycle import (
    router as lifecycle_router,
)
from services.hitl_service.schemas import (
    HITLActionResponse,
    HITLActionStatus,
    HITLEnqueueRequest,
)
from shared.events import TOPIC_HITL_ACTION_DECIDED, TOPIC_HITL_ACTION_REQUESTED
from shared.il_bills_guard import is_forbidden_payment
from shared.schemas_phase42_il_bills import IL_BILL_PAYMENT_FORBIDDEN

router = APIRouter()
settings = get_hitl_settings()


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "database_backend": "postgresql" if "postgresql" in settings.database_url else "sqlite",
    }


@router.post("/api/v1/hitl/enqueue", response_model=HITLActionResponse)
@router.post("/api/v1/hitl/actions", response_model=HITLActionResponse, include_in_schema=False)
async def enqueue_action(
    req: HITLEnqueueRequest,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> HITLActionResponse:
    from services.hitl_service import main as hitl_main

    if is_forbidden_payment(req.action_type, req.payload):
        raise HTTPException(status_code=403, detail=f"{IL_BILL_PAYMENT_FORBIDDEN}: '{req.action_type}' is forbidden.")
    payload = {k: v for k, v in req.payload.items() if k != "_auth_role"}
    if x_user_role and x_user_role.strip():
        payload["_auth_role"] = x_user_role.strip().lower()
    tenant_id = resolve_tenant(x_tenant_id, req.tenant_id)
    idem_key = resolve_idempotency_key(idempotency_key, req.idempotency_key)

    if idem_key:
        with hitl_main.get_hitl_session() as session:
            existing = find_existing_by_idempotency(session, tenant_id, idem_key)
            if existing is not None:
                return HITLActionResponse.model_validate(existing)

    now = datetime.now(UTC)
    policy = policy_engine.evaluate(
        req.action_type,
        auto_approve=req.auto_approve,
        now=now,
        ttl_override_seconds=req.ttl_seconds,
        learned_preferences=req.learned_preferences,
    )
    if req.auto_approve and not policy.auto_approve_allowed:
        raise HTTPException(
            status_code=403,
            detail=policy.block_reason or f"Auto-approve is blocked for action_type '{req.action_type}'",
        )

    should_auto_execute = req.auto_approve or policy.auto_approved_by_preference
    preview = build_dry_run_preview(req.action_type, payload)
    action_id = str(uuid4())[:8]

    note = req.decision_note or (
        "Auto-approved via Learned Preferences" if policy.auto_approved_by_preference else "Auto-executed via authorized Telegram task"
    )
    record = PendingActionModel(
        action_id=action_id, tenant_id=tenant_id, agent_name=req.agent_name, action_type=req.action_type,
        risk_level=policy.risk_level.value, summary=req.summary, payload=payload, dry_run_preview=preview,
        decision_note=note if should_auto_execute else None,
        status=HITLActionStatus.APPROVED.value if should_auto_execute else HITLActionStatus.PENDING.value,
        idempotency_key=idem_key, ttl_seconds=policy.ttl_seconds, expires_at=policy.expires_at,
        created_at=now, updated_at=now,
    )

    with hitl_main.get_hitl_session() as session:
        session.add(record)
        action = commit_or_return_duplicate(session, record, tenant_id, idem_key)
    if action.action_id != action_id:
        return action
    if should_auto_execute:
        with hitl_main.get_hitl_session() as session:
            persisted = session.get(PendingActionModel, action_id)
            if persisted is not None:
                await execute_action_handler_async(persisted, action_id, session)
                persisted.updated_at = datetime.now(UTC)
                session.commit()
                session.refresh(persisted)
                action = HITLActionResponse.model_validate(persisted)

    topic = TOPIC_HITL_ACTION_DECIDED if should_auto_execute else TOPIC_HITL_ACTION_REQUESTED
    event_type = "hitl.action.decided" if should_auto_execute else "hitl.action.requested"
    await hitl_main.event_bus.publish(
        topic=topic, event_type=event_type, key=action.action_id, payload=action.model_dump(mode="json")
    )
    return action


@router.get("/api/v1/hitl/pending", response_model=list[HITLActionResponse])
async def list_pending_actions(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> list[HITLActionResponse]:
    from services.hitl_service import main as hitl_main

    tenant_id = resolve_tenant(x_tenant_id)
    now = datetime.now(UTC)
    expired_actions: list[HITLActionResponse] = []
    active_actions: list[HITLActionResponse] = []

    with hitl_main.get_hitl_session() as session:
        stmt = (
            select(PendingActionModel)
            .where(
                PendingActionModel.status == HITLActionStatus.PENDING.value,
                PendingActionModel.tenant_id == tenant_id,
            )
            .order_by(PendingActionModel.created_at.desc())
        )
        for row in session.scalars(stmt).all():
            if expire_record_if_stale(row, now):
                expired_actions.append(HITLActionResponse.model_validate(row))
            else:
                active_actions.append(HITLActionResponse.model_validate(row))
        if expired_actions:
            session.commit()

    if expired_actions:
        await publish_expired_events(expired_actions)
    return active_actions


@router.get("/api/v1/hitl/{action_id}", response_model=HITLActionResponse)
async def get_action(
    action_id: str,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> HITLActionResponse:
    from services.hitl_service import main as hitl_main

    tenant_id = resolve_tenant(x_tenant_id)
    now = datetime.now(UTC)
    expired: list[HITLActionResponse] = []

    with hitl_main.get_hitl_session() as session:
        record = session.get(PendingActionModel, action_id)
        if not record or record.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail=f"Action '{action_id}' not found")
        if expire_record_if_stale(record, now):
            session.commit()
            session.refresh(record)
            expired.append(HITLActionResponse.model_validate(record))
        action = HITLActionResponse.model_validate(record)

    if expired:
        await publish_expired_events(expired)
    return action


router.include_router(lifecycle_router)

__all__ = [
    "decide_action",
    "edit_pending_action",
    "enqueue_action",
    "get_action",
    "health",
    "list_pending_actions",
    "router",
    "undo_action",
]

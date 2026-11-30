from contextlib import asynccontextmanager
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from fastapi import Body, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.db import PendingActionModel, get_hitl_session, init_hitl_db
from services.hitl_service.handlers import WRITE_HANDLERS
from services.hitl_service.policy_engine import policy_engine
from services.hitl_service.rollback import UndoNotSupportedError, execute_rollback
from shared.errors import register_error_handlers
from shared.events import (
    TOPIC_HITL_ACTION_DECIDED,
    TOPIC_HITL_ACTION_REQUESTED,
    KafkaEventBus,
)
from shared.observability import register_observability
from shared.schemas import ApprovalDecision, EnqueueActionRequest
from shared.tracing import init_tracing

TOPIC_HITL_ACTION_UNDONE = "hitl.action.undone"
TOPIC_HITL_ACTION_EXPIRED = "hitl.action.expired"
METRIC_HITL_ACTIONS_EXPIRED = "hitl_actions_expired_total"
_METRIC_HELP_EXPIRED = "Total number of HITL actions expired after passing TTL."

settings = get_hitl_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


class HITLActionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"
    EXPIRED = "expired"
    UNDONE = "undone"


class HITLEnqueueRequest(EnqueueActionRequest):
    tenant_id: str = "default"
    ttl_seconds: int | None = Field(default=None, ge=1)


class EditActionRequest(BaseModel):
    payload: dict[str, Any] | None = None
    summary: str | None = None
    reason: str | None = None


class UndoActionRequest(BaseModel):
    reason: str | None = None


class HITLActionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action_id: str
    tenant_id: str = "default"
    agent_name: str
    action_type: str
    risk_level: str = "MEDIUM"
    summary: str
    payload: dict[str, Any]
    status: HITLActionStatus = HITLActionStatus.PENDING
    decision_note: str | None = None
    execution_result: dict[str, Any] | None = None
    idempotency_key: str | None = None
    expires_at: datetime | None = None
    undone_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _resolve_tenant(header_tenant: str | None, body_tenant: str | None = None) -> str:
    if header_tenant and header_tenant.strip():
        return header_tenant.strip()
    if body_tenant and body_tenant.strip():
        return body_tenant.strip()
    return "default"


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _expire_record_if_stale(record: PendingActionModel, now: datetime) -> bool:
    if (
        record.status == HITLActionStatus.PENDING.value
        and record.expires_at is not None
        and _as_utc(record.expires_at) <= now
    ):
        record.status = HITLActionStatus.EXPIRED.value
        record.updated_at = now
        return True
    return False


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_hitl_db()
    await event_bus.start_producer()
    try:
        yield
    finally:
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace HITL Service",
    version="2.0.0",
    description="Human-in-the-Loop Approval Gate Microservice with Policy Engine, TTL, Idempotency & Undo",
    lifespan=lifespan,
)
metrics_registry = register_observability(app, settings.service_name)
register_error_handlers(app, settings.service_name)
init_tracing(app, settings.service_name)


async def _publish_expired_events(expired_actions: list[HITLActionResponse]) -> None:
    for action in expired_actions:
        metrics_registry.inc_counter(
            METRIC_HITL_ACTIONS_EXPIRED,
            _METRIC_HELP_EXPIRED,
            {"action_type": action.action_type, "tenant_id": action.tenant_id},
        )
        await event_bus.publish(
            topic=TOPIC_HITL_ACTION_EXPIRED,
            event_type="hitl.action.expired",
            key=action.action_id,
            payload=action.model_dump(mode="json"),
        )


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "database_backend": "postgresql" if "postgresql" in settings.database_url else "sqlite",
    }


@app.post("/api/v1/hitl/enqueue", response_model=HITLActionResponse)
@app.post("/api/v1/hitl/actions", response_model=HITLActionResponse, include_in_schema=False)
async def enqueue_action(
    req: HITLEnqueueRequest,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> HITLActionResponse:
    tenant_id = _resolve_tenant(x_tenant_id, req.tenant_id)
    idem_key = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None

    if idem_key:
        with get_hitl_session() as session:
            existing = session.scalars(
                select(PendingActionModel).where(
                    PendingActionModel.tenant_id == tenant_id,
                    PendingActionModel.idempotency_key == idem_key,
                )
            ).first()
            if existing is not None:
                return HITLActionResponse.model_validate(existing)

    now = datetime.now(UTC)
    policy = policy_engine.evaluate(
        req.action_type,
        auto_approve=req.auto_approve,
        now=now,
        ttl_override_seconds=req.ttl_seconds,
    )
    if req.auto_approve and not policy.auto_approve_allowed:
        raise HTTPException(
            status_code=403,
            detail=policy.block_reason
            or f"Auto-approve is blocked for action_type '{req.action_type}'",
        )

    action_id = str(uuid4())[:8]

    if req.auto_approve:
        handler = WRITE_HANDLERS.get(req.action_type)
        if not handler:
            raise HTTPException(
                status_code=500,
                detail=f"No execution handler registered for '{req.action_type}'",
            )
        note = req.decision_note or "Auto-executed via authorized Telegram task"
        record = PendingActionModel(
            action_id=action_id,
            tenant_id=tenant_id,
            agent_name=req.agent_name,
            action_type=req.action_type,
            risk_level=policy.risk_level.value,
            summary=req.summary,
            payload=req.payload,
            decision_note=note,
            status=HITLActionStatus.APPROVED.value,
            idempotency_key=idem_key,
            expires_at=policy.expires_at,
            created_at=now,
            updated_at=now,
        )
        with get_hitl_session() as session:
            session.add(record)
            try:
                record.execution_result = handler(req.payload)
                record.status = HITLActionStatus.EXECUTED.value
            except Exception as exc:
                record.status = HITLActionStatus.FAILED.value
                record.execution_result = {"error": str(exc)}
                record.updated_at = datetime.now(UTC)
                session.commit()
                session.refresh(record)
                raise HTTPException(
                    status_code=500,
                    detail=f"Execution failed for '{action_id}': {exc}",
                ) from exc

            record.updated_at = datetime.now(UTC)
            session.commit()
            session.refresh(record)
            action = HITLActionResponse.model_validate(record)

        await event_bus.publish(
            topic=TOPIC_HITL_ACTION_DECIDED,
            event_type="hitl.action.decided",
            key=action.action_id,
            payload=action.model_dump(mode="json"),
        )
        return action

    record = PendingActionModel(
        action_id=action_id,
        tenant_id=tenant_id,
        agent_name=req.agent_name,
        action_type=req.action_type,
        risk_level=policy.risk_level.value,
        summary=req.summary,
        payload=req.payload,
        status=HITLActionStatus.PENDING.value,
        idempotency_key=idem_key,
        expires_at=policy.expires_at,
        created_at=now,
        updated_at=now,
    )
    with get_hitl_session() as session:
        session.add(record)
        session.commit()
        session.refresh(record)
        action = HITLActionResponse.model_validate(record)

    await event_bus.publish(
        topic=TOPIC_HITL_ACTION_REQUESTED,
        event_type="hitl.action.requested",
        key=action.action_id,
        payload=action.model_dump(mode="json"),
    )
    return action


@app.get("/api/v1/hitl/pending", response_model=list[HITLActionResponse])
async def list_pending_actions(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> list[HITLActionResponse]:
    tenant_id = _resolve_tenant(x_tenant_id)
    now = datetime.now(UTC)
    expired_actions: list[HITLActionResponse] = []
    active_actions: list[HITLActionResponse] = []

    with get_hitl_session() as session:
        stmt = (
            select(PendingActionModel)
            .where(
                PendingActionModel.status == HITLActionStatus.PENDING.value,
                PendingActionModel.tenant_id == tenant_id,
            )
            .order_by(PendingActionModel.created_at.desc())
        )
        rows = session.scalars(stmt).all()
        for row in rows:
            if _expire_record_if_stale(row, now):
                expired_actions.append(HITLActionResponse.model_validate(row))
            else:
                active_actions.append(HITLActionResponse.model_validate(row))
        if expired_actions:
            session.commit()

    if expired_actions:
        await _publish_expired_events(expired_actions)
    return active_actions


@app.get("/api/v1/hitl/{action_id}", response_model=HITLActionResponse)
async def get_action(
    action_id: str,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> HITLActionResponse:
    tenant_id = _resolve_tenant(x_tenant_id)
    now = datetime.now(UTC)
    expired: list[HITLActionResponse] = []

    with get_hitl_session() as session:
        record = session.get(PendingActionModel, action_id)
        if not record or record.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail=f"Action '{action_id}' not found")
        if _expire_record_if_stale(record, now):
            session.commit()
            session.refresh(record)
            expired.append(HITLActionResponse.model_validate(record))
        action = HITLActionResponse.model_validate(record)

    if expired:
        await _publish_expired_events(expired)
    return action


@app.patch("/api/v1/hitl/{action_id}", response_model=HITLActionResponse)
async def edit_pending_action(
    action_id: str,
    edit: EditActionRequest,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> HITLActionResponse:
    tenant_id = _resolve_tenant(x_tenant_id)
    now = datetime.now(UTC)
    expired: list[HITLActionResponse] = []

    with get_hitl_session() as session:
        record = session.get(PendingActionModel, action_id)
        if not record or record.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail=f"Action '{action_id}' not found")
        if _expire_record_if_stale(record, now):
            session.commit()
            session.refresh(record)
            expired.append(HITLActionResponse.model_validate(record))
        else:
            if record.status != HITLActionStatus.PENDING.value:
                raise HTTPException(
                    status_code=409,
                    detail=f"Action '{action_id}' is '{record.status}' and cannot be edited",
                )
            if edit.payload is not None:
                record.payload = dict(edit.payload)
            if edit.summary is not None:
                record.summary = edit.summary
            if edit.reason is not None:
                record.decision_note = edit.reason
            record.updated_at = now
            session.commit()
            session.refresh(record)
            return HITLActionResponse.model_validate(record)

    await _publish_expired_events(expired)
    raise HTTPException(status_code=409, detail=f"Action '{action_id}' has expired")


@app.post("/api/v1/hitl/{action_id}/decide", response_model=HITLActionResponse)
async def decide_action(
    action_id: str,
    decision: ApprovalDecision,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> HITLActionResponse:
    tenant_id = _resolve_tenant(x_tenant_id)
    idem_key = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None
    now = datetime.now(UTC)
    expired: list[HITLActionResponse] = []

    with get_hitl_session() as session:
        record = session.get(PendingActionModel, action_id)
        if not record or record.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail=f"Action '{action_id}' not found")
        if idem_key and record.decision_idempotency_key == idem_key:
            return HITLActionResponse.model_validate(record)
        if _expire_record_if_stale(record, now):
            session.commit()
            session.refresh(record)
            expired.append(HITLActionResponse.model_validate(record))
        else:
            if record.status != HITLActionStatus.PENDING.value:
                raise HTTPException(
                    status_code=409,
                    detail=f"Action '{action_id}' is already '{record.status}'",
                )

            record.decision_note = decision.note
            record.decision_idempotency_key = idem_key
            record.updated_at = now

            if not decision.approve:
                record.status = HITLActionStatus.REJECTED.value
                session.commit()
                session.refresh(record)
                action = HITLActionResponse.model_validate(record)
            else:
                handler = WRITE_HANDLERS.get(record.action_type)
                if not handler:
                    raise HTTPException(
                        status_code=500,
                        detail=f"No execution handler registered for '{record.action_type}'",
                    )
                try:
                    record.status = HITLActionStatus.APPROVED.value
                    record.execution_result = handler(record.payload)
                    record.status = HITLActionStatus.EXECUTED.value
                except Exception as exc:
                    record.status = HITLActionStatus.FAILED.value
                    record.execution_result = {"error": str(exc)}
                    session.commit()
                    session.refresh(record)
                    raise HTTPException(
                        status_code=500,
                        detail=f"Execution failed for '{action_id}': {exc}",
                    ) from exc

                session.commit()
                session.refresh(record)
                action = HITLActionResponse.model_validate(record)

    if expired:
        await _publish_expired_events(expired)
        raise HTTPException(status_code=409, detail=f"Action '{action_id}' has expired")

    await event_bus.publish(
        topic=TOPIC_HITL_ACTION_DECIDED,
        event_type="hitl.action.decided",
        key=action.action_id,
        payload=action.model_dump(mode="json"),
    )
    return action


@app.post("/api/v1/hitl/{action_id}/undo", response_model=HITLActionResponse)
async def undo_action(
    action_id: str,
    req: UndoActionRequest | None = Body(default=None),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> HITLActionResponse:
    tenant_id = _resolve_tenant(x_tenant_id)
    now = datetime.now(UTC)

    with get_hitl_session() as session:
        record = session.get(PendingActionModel, action_id)
        if not record or record.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail=f"Action '{action_id}' not found")
        if record.status != HITLActionStatus.EXECUTED.value:
            raise HTTPException(
                status_code=409,
                detail=f"Action '{action_id}' is '{record.status}' and cannot be undone",
            )
        try:
            rollback_result = execute_rollback(
                record.action_type,
                record.payload,
                record.execution_result,
                tenant_id=record.tenant_id,
                metrics_registry=metrics_registry,
            )
        except UndoNotSupportedError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        record.status = HITLActionStatus.UNDONE.value
        record.undone_at = now
        record.updated_at = now
        record.execution_result = {**(record.execution_result or {}), "rollback": rollback_result}
        if req and req.reason:
            record.decision_note = req.reason
        session.commit()
        session.refresh(record)
        action = HITLActionResponse.model_validate(record)

    await event_bus.publish(
        topic=TOPIC_HITL_ACTION_UNDONE,
        event_type="hitl.action.undone",
        key=action.action_id,
        payload=action.model_dump(mode="json"),
    )
    return action

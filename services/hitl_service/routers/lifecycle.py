from datetime import UTC, datetime

from fastapi import APIRouter, Body, Header, HTTPException

from services.hitl_service.db import PendingActionModel
from services.hitl_service.handlers import build_dry_run_preview
from services.hitl_service.rollback import UndoNotSupportedError, execute_rollback
from services.hitl_service.routers.helpers import (
    TOPIC_HITL_ACTION_UNDONE,
    execute_action_handler_async,
    expire_record_if_stale,
    publish_expired_events,
    resolve_idempotency_key,
    resolve_tenant,
)
from services.hitl_service.schemas import (
    EditActionRequest,
    HITLActionResponse,
    HITLActionStatus,
    UndoActionRequest,
)
from shared.events import TOPIC_HITL_ACTION_DECIDED
from shared.il_bills_guard import is_forbidden_payment
from shared.schemas import ApprovalDecision
from shared.schemas_phase42_il_bills import IL_BILL_PAYMENT_FORBIDDEN

router = APIRouter()


@router.patch("/api/v1/hitl/{action_id}", response_model=HITLActionResponse)
async def edit_pending_action(
    action_id: str,
    edit: EditActionRequest,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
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
        else:
            if record.status != HITLActionStatus.PENDING.value:
                raise HTTPException(
                    status_code=409,
                    detail=f"Action '{action_id}' is '{record.status}' and cannot be edited",
                )
            if edit.payload is not None:
                if is_forbidden_payment(record.action_type, edit.payload):
                    raise HTTPException(
                        status_code=403,
                        detail=f"{IL_BILL_PAYMENT_FORBIDDEN}: automatic payment action is strictly forbidden.",
                    )
                new_payload = {k: v for k, v in edit.payload.items() if k != "_auth_role"}
                existing_role = (record.payload or {}).get("_auth_role")
                if x_user_role and x_user_role.strip():
                    new_payload["_auth_role"] = x_user_role.strip().lower()
                elif existing_role:
                    new_payload["_auth_role"] = existing_role
                record.payload = new_payload
                record.dry_run_preview = build_dry_run_preview(record.action_type, record.payload)
            elif x_user_role and x_user_role.strip():
                record.payload = {**(record.payload or {}), "_auth_role": x_user_role.strip().lower()}
            if edit.summary is not None:
                record.summary = edit.summary
            if edit.reason is not None:
                record.decision_note = edit.reason
            record.updated_at = now
            session.commit()
            session.refresh(record)
            return HITLActionResponse.model_validate(record)

    await publish_expired_events(expired)
    raise HTTPException(status_code=409, detail=f"Action '{action_id}' has expired")


@router.post("/api/v1/hitl/{action_id}/decide", response_model=HITLActionResponse)
async def decide_action(
    action_id: str,
    decision: ApprovalDecision,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> HITLActionResponse:
    from services.hitl_service import main as hitl_main

    tenant_id = resolve_tenant(x_tenant_id)
    idem_key = resolve_idempotency_key(idempotency_key)
    now = datetime.now(UTC)
    expired: list[HITLActionResponse] = []

    with hitl_main.get_hitl_session() as session:
        record = session.get(PendingActionModel, action_id)
        if not record or record.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail=f"Action '{action_id}' not found")
        if idem_key and record.decision_idempotency_key == idem_key:
            return HITLActionResponse.model_validate(record)
        if expire_record_if_stale(record, now):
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
            else:
                if is_forbidden_payment(record.action_type, record.payload):
                    raise HTTPException(
                        status_code=403,
                        detail=f"{IL_BILL_PAYMENT_FORBIDDEN}: automatic payment action '{record.action_type}' is strictly forbidden.",
                    )
                if x_user_role and x_user_role.strip():
                    record.payload = {**(record.payload or {}), "_auth_role": x_user_role.strip().lower()}
                await execute_action_handler_async(record, action_id, session)
            session.commit()
            session.refresh(record)
            action = HITLActionResponse.model_validate(record)

    if expired:
        await publish_expired_events(expired)
        raise HTTPException(status_code=409, detail=f"Action '{action_id}' has expired")

    await hitl_main.event_bus.publish(
        topic=TOPIC_HITL_ACTION_DECIDED,
        event_type="hitl.action.decided",
        key=action.action_id,
        payload=action.model_dump(mode="json"),
    )
    return action


@router.post("/api/v1/hitl/{action_id}/undo", response_model=HITLActionResponse)
async def undo_action(
    action_id: str,
    req: UndoActionRequest | None = Body(default=None),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> HITLActionResponse:
    from services.hitl_service import main as hitl_main

    tenant_id = resolve_tenant(x_tenant_id)
    now = datetime.now(UTC)

    with hitl_main.get_hitl_session() as session:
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
                metrics_registry=hitl_main.metrics_registry,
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

    await hitl_main.event_bus.publish(
        topic=TOPIC_HITL_ACTION_UNDONE,
        event_type="hitl.action.undone",
        key=action.action_id,
        payload=action.model_dump(mode="json"),
    )
    return action

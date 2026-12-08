import asyncio
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from services.hitl_service.db import PendingActionModel
from services.hitl_service.policy_engine import HIGH_IMPACT_RISKS, RiskLevel
from services.hitl_service.rollback import RollbackNotReadyError, verify_rollback_ready
from services.hitl_service.schemas import HITLActionResponse, HITLActionStatus

TOPIC_HITL_ACTION_UNDONE = "hitl.action.undone"
TOPIC_HITL_ACTION_EXPIRED = "hitl.action.expired"
METRIC_HITL_ACTIONS_EXPIRED = "hitl_actions_expired_total"
_METRIC_HELP_EXPIRED = "Total number of HITL actions expired after passing TTL."


def resolve_tenant(header_tenant: str | None, body_tenant: str | None = None) -> str:
    if header_tenant and header_tenant.strip():
        return header_tenant.strip()
    if body_tenant and body_tenant.strip():
        return body_tenant.strip()
    return "default"


def resolve_idempotency_key(header_key: str | None, body_key: str | None = None) -> str | None:
    if header_key and header_key.strip():
        return header_key.strip()
    if body_key and body_key.strip():
        return body_key.strip()
    return None


def as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def expire_record_if_stale(record: PendingActionModel, now: datetime) -> bool:
    if (
        record.status == HITLActionStatus.PENDING.value
        and record.expires_at is not None
        and as_utc(record.expires_at) <= now
    ):
        record.status = HITLActionStatus.EXPIRED.value
        record.updated_at = now
        return True
    return False


async def publish_expired_events(expired_actions: list[HITLActionResponse]) -> None:
    from services.hitl_service import main as hitl_main

    for action in expired_actions:
        hitl_main.metrics_registry.inc_counter(
            METRIC_HITL_ACTIONS_EXPIRED,
            _METRIC_HELP_EXPIRED,
            {"action_type": action.action_type, "tenant_id": action.tenant_id},
        )
        await hitl_main.event_bus.publish(
            topic=TOPIC_HITL_ACTION_EXPIRED,
            event_type="hitl.action.expired",
            key=action.action_id,
            payload=action.model_dump(mode="json"),
        )


def find_existing_by_idempotency(
    session: Any, tenant_id: str, idem_key: str | None
) -> PendingActionModel | None:
    if not idem_key:
        return None
    return session.scalars(
        select(PendingActionModel).where(
            PendingActionModel.tenant_id == tenant_id,
            PendingActionModel.idempotency_key == idem_key,
        )
    ).first()


def commit_or_return_duplicate(
    session: Any, record: PendingActionModel, tenant_id: str, idem_key: str | None
) -> HITLActionResponse:
    try:
        session.commit()
        session.refresh(record)
        return HITLActionResponse.model_validate(record)
    except IntegrityError:
        session.rollback()
        existing = find_existing_by_idempotency(session, tenant_id, idem_key)
        if existing is not None:
            return HITLActionResponse.model_validate(existing)
        raise


def execute_action_handler(
    record: PendingActionModel,
    action_id: str,
    session: Any,
) -> dict[str, Any]:
    from services.hitl_service import main as hitl_main

    handler = hitl_main.WRITE_HANDLERS.get(record.action_type)
    if not handler:
        raise HTTPException(
            status_code=500,
            detail=f"No execution handler registered for '{record.action_type}'",
        )

    rollback_check: dict[str, Any] | None = None
    if record.risk_level in {r.value for r in HIGH_IMPACT_RISKS}:
        try:
            rollback_check = verify_rollback_ready(
                record.action_type,
                RiskLevel(record.risk_level),
                record.payload,
            )
        except RollbackNotReadyError as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc

    try:
        record.status = HITLActionStatus.APPROVED.value
        result = handler(record.payload)
        if rollback_check is not None and isinstance(result, dict):
            result = {**result, "rollback_readiness": rollback_check}
        record.execution_result = result
        record.status = HITLActionStatus.EXECUTED.value
        return result
    except HTTPException:
        raise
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


async def execute_action_handler_async(
    record: PendingActionModel,
    action_id: str,
    session: Any,
) -> dict[str, Any]:
    """Non-blocking wrapper running sync write handlers in a worker thread so /health stays responsive."""
    from services.hitl_service import main as hitl_main

    handler = hitl_main.WRITE_HANDLERS.get(record.action_type)
    if not handler:
        raise HTTPException(
            status_code=500,
            detail=f"No execution handler registered for '{record.action_type}'",
        )

    rollback_check: dict[str, Any] | None = None
    if record.risk_level in {r.value for r in HIGH_IMPACT_RISKS}:
        try:
            rollback_check = verify_rollback_ready(
                record.action_type,
                RiskLevel(record.risk_level),
                record.payload,
            )
        except RollbackNotReadyError as exc:
            raise HTTPException(status_code=412, detail=str(exc)) from exc

    try:
        record.status = HITLActionStatus.APPROVED.value
        result = await asyncio.to_thread(handler, record.payload)
        if rollback_check is not None and isinstance(result, dict):
            result = {**result, "rollback_readiness": rollback_check}
        record.execution_result = result
        record.status = HITLActionStatus.EXECUTED.value
        return result
    except HTTPException:
        raise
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

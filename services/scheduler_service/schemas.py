from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from services.scheduler_service.db import JobRunModel, ScheduledJobModel
from shared.auth_utils import DEFAULT_TENANT_ID
from shared.schemas import CreateScheduledJobRequest, ScheduledJob


class ScheduledJobResponse(ScheduledJob):
    model_config = ConfigDict(from_attributes=True)

    tenant_id: str = DEFAULT_TENANT_ID
    cron_expression: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CreateScheduledJobPayload(CreateScheduledJobRequest):
    tenant_id: str | None = None
    cron_expression: str | None = None


class JobRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: str
    job_id: str
    tenant_id: str = DEFAULT_TENANT_ID
    status: str
    started_at: datetime
    finished_at: datetime | None = None
    result: dict[str, Any] | None = None
    error: str | None = None


def resolve_tenant_id(header_tenant_id: str | None, body_tenant_id: str | None = None) -> str:
    candidate = (header_tenant_id or body_tenant_id or DEFAULT_TENANT_ID).strip()
    return candidate or DEFAULT_TENANT_ID


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def model_to_job(record: ScheduledJobModel) -> ScheduledJobResponse:
    return ScheduledJobResponse(
        job_id=record.job_id,
        tenant_id=record.tenant_id or DEFAULT_TENANT_ID,
        name=record.name,
        job_type=record.job_type,
        interval_minutes=record.interval_minutes,
        cron_expression=record.cron_expression,
        enabled=record.enabled,
        payload=record.payload or {},
        last_run_at=ensure_utc(record.last_run_at) if record.last_run_at else None,
        last_status=record.last_status,
        last_result=record.last_result,
        created_at=ensure_utc(record.created_at) if record.created_at else None,
        updated_at=ensure_utc(record.updated_at) if record.updated_at else None,
    )


def model_to_run(record: JobRunModel) -> JobRunResponse:
    return JobRunResponse(
        run_id=record.run_id,
        job_id=record.job_id,
        tenant_id=record.tenant_id or DEFAULT_TENANT_ID,
        status=record.status,
        started_at=ensure_utc(record.started_at),
        finished_at=ensure_utc(record.finished_at) if record.finished_at else None,
        result=record.result,
        error=record.error,
    )

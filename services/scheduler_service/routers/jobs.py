from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from sqlalchemy import delete, select

from services.scheduler_service.config import get_scheduler_settings
from services.scheduler_service.cron import CronError, validate_cron
from services.scheduler_service.db import (
    JobRunModel,
    ScheduledJobModel,
    get_scheduler_session,
    init_scheduler_db,
)
from services.scheduler_service.schemas import (
    CreateScheduledJobPayload,
    JobRunResponse,
    ScheduledJobResponse,
    model_to_job,
    model_to_run,
    resolve_tenant_id,
)
from services.scheduler_service.services.runner import execute_job
from services.scheduler_service.services.store import jobs_store

router = APIRouter()
settings = get_scheduler_settings()


@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "scheduler_auto_start": settings.scheduler_auto_start,
        "jobs_count": len(jobs_store),
        "database_backend": "postgresql" if "postgresql" in settings.database_url else "sqlite",
    }


@router.get("/api/v1/scheduler/jobs", response_model=list[ScheduledJobResponse])
def list_jobs(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> list[ScheduledJobResponse]:
    tenant_id = resolve_tenant_id(x_tenant_id)
    return jobs_store.values(tenant_id=tenant_id)


@router.post("/api/v1/scheduler/jobs", response_model=ScheduledJobResponse)
def create_job(
    req: CreateScheduledJobPayload,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> ScheduledJobResponse:
    normalized_cron: str | None = None
    if req.cron_expression is not None and req.cron_expression.strip():
        try:
            normalized_cron = validate_cron(req.cron_expression)
        except CronError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    tenant_id = resolve_tenant_id(x_tenant_id, req.tenant_id)
    init_scheduler_db()
    now = datetime.now(UTC)
    with get_scheduler_session() as session:
        existing = session.get(ScheduledJobModel, req.job_id)
        if existing is not None:
            raise HTTPException(status_code=409, detail=f"Job '{req.job_id}' already exists")
        record = ScheduledJobModel(
            job_id=req.job_id,
            tenant_id=tenant_id,
            name=req.name,
            job_type=req.job_type,
            interval_minutes=req.interval_minutes,
            cron_expression=normalized_cron,
            enabled=req.enabled,
            payload=dict(req.payload or {}),
            created_at=now,
            updated_at=now,
        )
        session.add(record)
        session.commit()
        session.refresh(record)
        return model_to_job(record)


@router.post("/api/v1/scheduler/jobs/{job_id}/trigger", response_model=ScheduledJobResponse)
async def trigger_job(
    job_id: str,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> ScheduledJobResponse:
    tenant_id = resolve_tenant_id(x_tenant_id)
    job = jobs_store.get_for_tenant(job_id, tenant_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return await execute_job(job)


@router.get("/api/v1/scheduler/jobs/{job_id}/runs", response_model=list[JobRunResponse])
def list_job_runs(
    job_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> list[JobRunResponse]:
    tenant_id = resolve_tenant_id(x_tenant_id)
    init_scheduler_db()
    with get_scheduler_session() as session:
        job = session.scalar(
            select(ScheduledJobModel).where(
                ScheduledJobModel.job_id == job_id,
                ScheduledJobModel.tenant_id == tenant_id,
            )
        )
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        stmt = (
            select(JobRunModel)
            .where(JobRunModel.job_id == job_id, JobRunModel.tenant_id == tenant_id)
            .order_by(JobRunModel.started_at.desc())
            .limit(limit)
        )
        rows = session.scalars(stmt).all()
        return [model_to_run(row) for row in rows]


@router.delete("/api/v1/scheduler/jobs/{job_id}")
def delete_job(
    job_id: str,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> dict[str, Any]:
    tenant_id = resolve_tenant_id(x_tenant_id)
    init_scheduler_db()
    with get_scheduler_session() as session:
        record = session.scalar(
            select(ScheduledJobModel).where(
                ScheduledJobModel.job_id == job_id,
                ScheduledJobModel.tenant_id == tenant_id,
            )
        )
        if record is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        session.execute(
            delete(JobRunModel).where(
                JobRunModel.job_id == job_id,
                JobRunModel.tenant_id == tenant_id,
            )
        )
        session.delete(record)
        session.commit()
        return {"deleted": True, "job_id": job_id}

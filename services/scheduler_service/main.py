import asyncio
import logging
from collections.abc import Iterable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, func, select

from services.scheduler_service.config import get_scheduler_settings
from services.scheduler_service.cron import CronError, is_cron_due, validate_cron
from services.scheduler_service.db import (
    JobRunModel,
    ScheduledJobModel,
    get_scheduler_session,
    init_scheduler_db,
)
from services.scheduler_service.github_pr_watcher import run_github_pr_watch
from shared.auth_utils import DEFAULT_TENANT_ID
from shared.errors import register_error_handlers
from shared.events import TOPIC_SCHEDULER_JOB_EXECUTED, KafkaEventBus
from shared.observability import register_observability
from shared.schemas import CreateScheduledJobRequest, ScheduledJob
from shared.tracing import init_tracing

logger = logging.getLogger(__name__)

settings = get_scheduler_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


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


def _resolve_tenant_id(header_tenant_id: str | None, body_tenant_id: str | None = None) -> str:
    candidate = (header_tenant_id or body_tenant_id or DEFAULT_TENANT_ID).strip()
    return candidate or DEFAULT_TENANT_ID


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _model_to_job(record: ScheduledJobModel) -> ScheduledJobResponse:
    return ScheduledJobResponse(
        job_id=record.job_id,
        tenant_id=record.tenant_id or DEFAULT_TENANT_ID,
        name=record.name,
        job_type=record.job_type,
        interval_minutes=record.interval_minutes,
        cron_expression=record.cron_expression,
        enabled=record.enabled,
        payload=record.payload or {},
        last_run_at=_ensure_utc(record.last_run_at) if record.last_run_at else None,
        last_status=record.last_status,
        last_result=record.last_result,
        created_at=_ensure_utc(record.created_at) if record.created_at else None,
        updated_at=_ensure_utc(record.updated_at) if record.updated_at else None,
    )


def _model_to_run(record: JobRunModel) -> JobRunResponse:
    return JobRunResponse(
        run_id=record.run_id,
        job_id=record.job_id,
        tenant_id=record.tenant_id or DEFAULT_TENANT_ID,
        status=record.status,
        started_at=_ensure_utc(record.started_at),
        finished_at=_ensure_utc(record.finished_at) if record.finished_at else None,
        result=record.result,
        error=record.error,
    )


def build_default_jobs() -> dict[str, ScheduledJobResponse]:
    return {
        "morning_brief": ScheduledJobResponse(
            job_id="morning_brief",
            name="Daily Morning Brief",
            job_type="morning_brief",
            interval_minutes=settings.morning_brief_interval_minutes,
            cron_expression="0 8 * * 0-4",
            enabled=True,
            payload={
                "prompt": (
                    "הכן לי בריף בוקר מהמיילים, הדרייב (כולל חיפוש SPEC ב-RAG), "
                    "היומן ו-GitHub, והצע פעולות נדרשות."
                )
            },
        ),
        "drive_rag_sync": ScheduledJobResponse(
            job_id="drive_rag_sync",
            name="Google Drive SPEC to RAG Sync",
            job_type="drive_rag_sync",
            interval_minutes=settings.drive_sync_interval_minutes,
            cron_expression=None,
            enabled=True,
            payload={
                "doc_id": "drv_spec_sync_latest",
                "title": "Scheduled_Drive_SPEC_Sync.md",
                "project": "devworkspace-ops-crew",
                "content": (
                    "Automated periodic sync of Google Drive engineering SPEC documents "
                    "into ChromaDB RAG and Elasticsearch search index."
                ),
            },
        ),
    }


class PersistentJobsStore:
    """SQLAlchemy-backed job store preserving dict-like compatibility for tests and callers."""

    def _upsert_in_session(self, session: Any, job: ScheduledJob) -> ScheduledJobModel:
        now = datetime.now(UTC)
        cron_expr = getattr(job, "cron_expression", None)
        tenant_id = getattr(job, "tenant_id", None) or DEFAULT_TENANT_ID
        existing = session.get(ScheduledJobModel, job.job_id)
        if existing is None:
            record = ScheduledJobModel(
                job_id=job.job_id,
                tenant_id=tenant_id,
                name=job.name,
                job_type=job.job_type,
                interval_minutes=job.interval_minutes,
                cron_expression=cron_expr,
                enabled=job.enabled,
                payload=dict(job.payload or {}),
                last_run_at=job.last_run_at,
                last_status=job.last_status,
                last_result=job.last_result,
                created_at=now,
                updated_at=now,
            )
            session.add(record)
            return record

        existing.tenant_id = tenant_id
        existing.name = job.name
        existing.job_type = job.job_type
        existing.interval_minutes = job.interval_minutes
        existing.cron_expression = cron_expr
        existing.enabled = job.enabled
        existing.payload = dict(job.payload or {})
        existing.last_run_at = job.last_run_at
        existing.last_status = job.last_status
        existing.last_result = job.last_result
        existing.updated_at = now
        return existing

    def clear(self) -> None:
        init_scheduler_db()
        with get_scheduler_session() as session:
            session.execute(delete(JobRunModel))
            session.execute(delete(ScheduledJobModel))
            session.commit()

    def update(self, jobs: Mapping[str, ScheduledJob] | Iterable[tuple[str, ScheduledJob]]) -> None:
        init_scheduler_db()
        items = jobs.items() if isinstance(jobs, Mapping) else jobs
        with get_scheduler_session() as session:
            for _, job in items:
                self._upsert_in_session(session, job)
            session.commit()

    def get(self, job_id: str, default: Any = None) -> ScheduledJobResponse | Any:
        init_scheduler_db()
        with get_scheduler_session() as session:
            record = session.get(ScheduledJobModel, job_id)
            return _model_to_job(record) if record is not None else default

    def __contains__(self, job_id: object) -> bool:
        if not isinstance(job_id, str):
            return False
        return self.get(job_id) is not None

    def __getitem__(self, job_id: str) -> ScheduledJobResponse:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def __setitem__(self, job_id: str, job: ScheduledJob) -> None:
        init_scheduler_db()
        with get_scheduler_session() as session:
            if job.job_id != job_id:
                job = job.model_copy(update={"job_id": job_id})
            self._upsert_in_session(session, job)
            session.commit()

    def __delitem__(self, job_id: str) -> None:
        init_scheduler_db()
        with get_scheduler_session() as session:
            record = session.get(ScheduledJobModel, job_id)
            if record is None:
                raise KeyError(job_id)
            session.execute(delete(JobRunModel).where(JobRunModel.job_id == job_id))
            session.delete(record)
            session.commit()

    def __len__(self) -> int:
        init_scheduler_db()
        with get_scheduler_session() as session:
            count = session.scalar(select(func.count()).select_from(ScheduledJobModel))
            return int(count or 0)

    def values(self, tenant_id: str | None = None) -> list[ScheduledJobResponse]:
        init_scheduler_db()
        with get_scheduler_session() as session:
            stmt = select(ScheduledJobModel)
            if tenant_id is not None:
                stmt = stmt.where(ScheduledJobModel.tenant_id == tenant_id)
            stmt = stmt.order_by(ScheduledJobModel.created_at.asc())
            rows = session.scalars(stmt).all()
            return [_model_to_job(row) for row in rows]

    def get_for_tenant(self, job_id: str, tenant_id: str) -> ScheduledJobResponse | None:
        init_scheduler_db()
        with get_scheduler_session() as session:
            stmt = select(ScheduledJobModel).where(
                ScheduledJobModel.job_id == job_id,
                ScheduledJobModel.tenant_id == tenant_id,
            )
            record = session.scalar(stmt)
            return _model_to_job(record) if record is not None else None

    def keys(self) -> list[str]:
        return [job.job_id for job in self.values()]

    def items(self) -> list[tuple[str, ScheduledJobResponse]]:
        return [(job.job_id, job) for job in self.values()]


def seed_default_jobs_if_empty() -> None:
    """Seed default jobs when the scheduled_jobs table is empty."""
    init_scheduler_db()
    with get_scheduler_session() as session:
        existing_count = session.scalar(select(func.count()).select_from(ScheduledJobModel))
        if existing_count and existing_count > 0:
            return
        now = datetime.now(UTC)
        for job in build_default_jobs().values():
            session.add(
                ScheduledJobModel(
                    job_id=job.job_id,
                    name=job.name,
                    job_type=job.job_type,
                    interval_minutes=job.interval_minutes,
                    cron_expression=job.cron_expression,
                    enabled=job.enabled,
                    payload=dict(job.payload or {}),
                    created_at=now,
                    updated_at=now,
                )
            )
        session.commit()


jobs_store = PersistentJobsStore()
_scheduler_task: asyncio.Task[None] | None = None


def is_job_due(job: ScheduledJobResponse, now: datetime) -> bool:
    """Determine whether an enabled job should execute at `now`."""
    if not job.enabled:
        return False
    now_utc = _ensure_utc(now)
    if job.cron_expression:
        return is_cron_due(job.cron_expression, now_utc, job.last_run_at)
    if job.last_run_at is None:
        return True
    return (now_utc - _ensure_utc(job.last_run_at)).total_seconds() >= job.interval_minutes * 60


async def execute_job(job: ScheduledJob) -> ScheduledJobResponse:
    """Execute a scheduled job, persist run history and job state, and publish a Kafka event."""
    started_at = datetime.now(UTC)
    error_message: str | None = None
    run_status: str
    run_result: dict[str, Any]
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            if job.job_type in ("morning_brief", "ops_run"):
                prompt = str(
                    job.payload.get("prompt")
                    or "הכן לי בריף בוקר מהמיילים, הדרייב ו-GitHub, והצע פעולות נדרשות."
                )
                ops_payload: dict[str, Any] = {"prompt": prompt}
                if job.payload.get("auto_approve"):
                    ops_payload["auto_approve"] = True
                    ops_payload["source"] = str(job.payload.get("source") or "scheduler")
                resp = await client.post(
                    f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run",
                    json=ops_payload,
                )
                resp.raise_for_status()
                raw_result = resp.json()
            elif job.job_type == "drive_rag_sync":
                ingest_payload = {
                    "doc_id": str(job.payload.get("doc_id") or f"sync_{job.job_id}"),
                    "title": str(job.payload.get("title") or "Scheduled_Drive_SPEC_Sync.md"),
                    "content": str(
                        job.payload.get("content")
                        or "Automated periodic sync of Google Drive engineering SPEC documents into ChromaDB RAG."
                    ),
                    "project": str(job.payload.get("project") or "devworkspace-ops-crew"),
                    "source_url": job.payload.get("source_url"),
                }
                last_exc: Exception | None = None
                raw_result = {}
                for attempt in range(3):
                    try:
                        resp = await client.post(
                            f"{settings.rag_service_url.rstrip('/')}/api/v1/rag/ingest",
                            json=ingest_payload,
                        )
                        resp.raise_for_status()
                        raw_result = resp.json()
                        last_exc = None
                        break
                    except (httpx.ConnectError, httpx.TimeoutException) as exc:
                        last_exc = exc
                        if attempt < 2:
                            await asyncio.sleep(2.0 * (attempt + 1))
                if last_exc is not None:
                    raise last_exc
            elif job.job_type == "github_pr_watch":
                raw_result = await run_github_pr_watch(client, job.payload, settings)
            else:
                raise ValueError(f"Unsupported job_type: {job.job_type}")

        run_status = "succeeded"
        run_result = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
    except Exception as exc:
        logger.warning("Scheduled job '%s' failed: %s", job.job_id, exc)
        run_status = "failed"
        error_message = str(exc)
        run_result = {"error": error_message}

    finished_at = datetime.now(UTC)

    init_scheduler_db()
    tenant_id = getattr(job, "tenant_id", None) or DEFAULT_TENANT_ID
    with get_scheduler_session() as session:
        record = session.get(ScheduledJobModel, job.job_id)
        if record is None:
            record = ScheduledJobModel(
                job_id=job.job_id,
                tenant_id=tenant_id,
                name=job.name,
                job_type=job.job_type,
                interval_minutes=job.interval_minutes,
                cron_expression=getattr(job, "cron_expression", None),
                enabled=job.enabled,
                payload=dict(job.payload or {}),
                created_at=started_at,
                updated_at=finished_at,
            )
            session.add(record)

        record.payload = dict(job.payload or {})
        record.last_run_at = started_at
        record.last_status = run_status
        record.last_result = run_result
        record.updated_at = finished_at

        run_record = JobRunModel(
            run_id=str(uuid4()),
            tenant_id=record.tenant_id or tenant_id,
            job_id=job.job_id,
            status=run_status,
            started_at=started_at,
            finished_at=finished_at,
            result=run_result,
            error=error_message,
        )
        session.add(run_record)
        session.commit()
        session.refresh(record)
        updated_job = _model_to_job(record)

    await event_bus.publish(
        topic=TOPIC_SCHEDULER_JOB_EXECUTED,
        event_type="scheduler.job.executed",
        key=updated_job.job_id,
        payload={
            "job_id": updated_job.job_id,
            "name": updated_job.name,
            "job_type": updated_job.job_type,
            "status": updated_job.last_status,
            "executed_at": updated_job.last_run_at.isoformat() if updated_job.last_run_at else None,
            "result": updated_job.last_result,
        },
    )
    return updated_job


async def _scheduler_loop() -> None:
    try:
        while True:
            now = datetime.now(UTC)
            for job in jobs_store.values():
                if is_job_due(job, now):
                    await execute_job(job)
            await asyncio.sleep(30)
    except asyncio.CancelledError:
        pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _scheduler_task
    init_scheduler_db()
    seed_default_jobs_if_empty()
    await event_bus.start_producer()
    if settings.scheduler_auto_start:
        _scheduler_task = asyncio.create_task(_scheduler_loop())
    try:
        yield
    finally:
        if _scheduler_task is not None:
            _scheduler_task.cancel()
            try:
                await _scheduler_task
            except asyncio.CancelledError:
                pass
            _scheduler_task = None
        await event_bus.stop()


app = FastAPI(
    title="DevWorkspace Scheduler Service",
    version="2.0.0",
    description="Persistent scheduled automation service with Cron support and run history",
    lifespan=lifespan,
)
register_error_handlers(app, settings.service_name)
register_observability(app, settings.service_name)
init_tracing(app, settings.service_name)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "scheduler_auto_start": settings.scheduler_auto_start,
        "jobs_count": len(jobs_store),
        "database_backend": "postgresql" if "postgresql" in settings.database_url else "sqlite",
    }


@app.get("/api/v1/scheduler/jobs", response_model=list[ScheduledJobResponse])
def list_jobs(
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> list[ScheduledJobResponse]:
    tenant_id = _resolve_tenant_id(x_tenant_id)
    return jobs_store.values(tenant_id=tenant_id)


@app.post("/api/v1/scheduler/jobs", response_model=ScheduledJobResponse)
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

    tenant_id = _resolve_tenant_id(x_tenant_id, req.tenant_id)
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
        return _model_to_job(record)


@app.post("/api/v1/scheduler/jobs/{job_id}/trigger", response_model=ScheduledJobResponse)
async def trigger_job(
    job_id: str,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> ScheduledJobResponse:
    tenant_id = _resolve_tenant_id(x_tenant_id)
    job = jobs_store.get_for_tenant(job_id, tenant_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return await execute_job(job)


@app.get("/api/v1/scheduler/jobs/{job_id}/runs", response_model=list[JobRunResponse])
def list_job_runs(
    job_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> list[JobRunResponse]:
    tenant_id = _resolve_tenant_id(x_tenant_id)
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
        return [_model_to_run(row) for row in rows]


@app.delete("/api/v1/scheduler/jobs/{job_id}")
def delete_job(
    job_id: str,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> dict[str, Any]:
    tenant_id = _resolve_tenant_id(x_tenant_id)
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

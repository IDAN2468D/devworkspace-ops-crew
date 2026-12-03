from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select

from services.scheduler_service.config import get_scheduler_settings
from services.scheduler_service.db import (
    JobRunModel,
    ScheduledJobModel,
    get_scheduler_session,
    init_scheduler_db,
)
from services.scheduler_service.schemas import ScheduledJobResponse, model_to_job
from shared.auth_utils import DEFAULT_TENANT_ID
from shared.schemas import ScheduledJob

settings = get_scheduler_settings()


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

        existing.tenant_id, existing.name, existing.job_type = tenant_id, job.name, job.job_type
        existing.interval_minutes, existing.cron_expression = job.interval_minutes, cron_expr
        existing.enabled, existing.payload = job.enabled, dict(job.payload or {})
        existing.last_run_at, existing.last_status = job.last_run_at, job.last_status
        existing.last_result, existing.updated_at = job.last_result, now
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
            return model_to_job(record) if record is not None else default

    def __contains__(self, job_id: object) -> bool:
        return isinstance(job_id, str) and self.get(job_id) is not None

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
            return [model_to_job(row) for row in rows]

    def get_for_tenant(self, job_id: str, tenant_id: str) -> ScheduledJobResponse | None:
        init_scheduler_db()
        with get_scheduler_session() as session:
            stmt = select(ScheduledJobModel).where(
                ScheduledJobModel.job_id == job_id,
                ScheduledJobModel.tenant_id == tenant_id,
            )
            record = session.scalar(stmt)
            return model_to_job(record) if record is not None else None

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

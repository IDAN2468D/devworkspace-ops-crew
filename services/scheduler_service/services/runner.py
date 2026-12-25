import asyncio
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx

from services.scheduler_service.config import get_scheduler_settings
from services.scheduler_service.cron import is_cron_due
from services.scheduler_service.db import (
    JobRunModel,
    ScheduledJobModel,
    get_scheduler_session,
    init_scheduler_db,
)
from services.scheduler_service.deals_watch_job import DEALS_JOB_TYPES, dispatch_deals_job
from services.scheduler_service.github_pr_watcher import run_github_pr_watch
from services.scheduler_service.il_lifeops_jobs import IL_LIFEOPS_JOB_TYPES, dispatch_il_lifeops_job
from services.scheduler_service.lifeops_jobs import LIFEOPS_JOB_TYPES, dispatch_lifeops_job
from services.scheduler_service.operator_jobs import OPERATOR_JOB_TYPES, dispatch_operator_job
from services.scheduler_service.phase9_jobs import PHASE9_JOB_TYPES, dispatch_phase9_job
from services.scheduler_service.schemas import ScheduledJobResponse, ensure_utc, model_to_job
from services.scheduler_service.services.store import jobs_store
from shared.auth_utils import DEFAULT_TENANT_ID
from shared.events import TOPIC_SCHEDULER_JOB_EXECUTED, KafkaEventBus
from shared.schemas import ScheduledJob

logger = logging.getLogger(__name__)

settings = get_scheduler_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


def is_job_due(job: ScheduledJobResponse, now: datetime) -> bool:
    """Determine whether an enabled job should execute at `now`."""
    if not job.enabled:
        return False
    now_utc = ensure_utc(now)
    if job.cron_expression:
        return is_cron_due(job.cron_expression, now_utc, job.last_run_at)
    if job.last_run_at is None:
        return True
    return (now_utc - ensure_utc(job.last_run_at)).total_seconds() >= job.interval_minutes * 60


async def _dispatch_job_request(client: httpx.AsyncClient, job: ScheduledJob) -> Any:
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
        return resp.json()

    if job.job_type == "drive_rag_sync":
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
        for attempt in range(3):
            try:
                resp = await client.post(
                    f"{settings.rag_service_url.rstrip('/')}/api/v1/rag/ingest",
                    json=ingest_payload,
                )
                resp.raise_for_status()
                return resp.json()
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < 2:
                    await asyncio.sleep(2.0 * (attempt + 1))
        if last_exc is not None:
            raise last_exc
        return {}

    if job.job_type == "github_pr_watch":
        return await run_github_pr_watch(client, job.payload, settings)

    if job.job_type in OPERATOR_JOB_TYPES:
        return await dispatch_operator_job(job.job_type, client, job.payload, settings, event_bus=event_bus)

    if job.job_type in LIFEOPS_JOB_TYPES:
        return await dispatch_lifeops_job(job.job_type, client, job.payload, settings, event_bus=event_bus)

    if job.job_type in PHASE9_JOB_TYPES:
        return await dispatch_phase9_job(job.job_type, client, job.payload, settings, event_bus=event_bus)

    if job.job_type in IL_LIFEOPS_JOB_TYPES:
        return await dispatch_il_lifeops_job(job.job_type, client, job.payload, settings, event_bus=event_bus)

    if job.job_type in DEALS_JOB_TYPES:
        return await dispatch_deals_job(job.job_type, client, job.payload, settings, event_bus=event_bus)

    raise ValueError(f"Unsupported job_type: {job.job_type}")


async def execute_job(job: ScheduledJob) -> ScheduledJobResponse:
    """Execute a scheduled job, persist run history and job state, and publish a Kafka event."""
    started_at = datetime.now(UTC)
    error_message: str | None = None
    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            raw_result = await _dispatch_job_request(client, job)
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
        updated_job = model_to_job(record)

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


async def scheduler_loop() -> None:
    try:
        while True:
            now = datetime.now(UTC)
            for job in jobs_store.values():
                if is_job_due(job, now):
                    await execute_job(job)
            await asyncio.sleep(30)
    except asyncio.CancelledError:
        pass

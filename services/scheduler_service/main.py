import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException

from services.scheduler_service.config import get_scheduler_settings
from shared.errors import register_error_handlers
from shared.events import TOPIC_SCHEDULER_JOB_EXECUTED, KafkaEventBus
from shared.observability import register_observability
from shared.schemas import CreateScheduledJobRequest, ScheduledJob

logger = logging.getLogger(__name__)

settings = get_scheduler_settings()
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)


def build_default_jobs() -> dict[str, ScheduledJob]:
    return {
        "morning_brief": ScheduledJob(
            job_id="morning_brief",
            name="Daily Morning Brief",
            job_type="morning_brief",
            interval_minutes=settings.morning_brief_interval_minutes,
            enabled=True,
            payload={
                "prompt": (
                    "הכן לי בריף בוקר מהמיילים, הדרייב (כולל חיפוש SPEC ב-RAG), "
                    "היומן ו-GitHub, והצע פעולות נדרשות."
                )
            },
        ),
        "drive_rag_sync": ScheduledJob(
            job_id="drive_rag_sync",
            name="Google Drive SPEC to RAG Sync",
            job_type="drive_rag_sync",
            interval_minutes=settings.drive_sync_interval_minutes,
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


jobs_store: dict[str, ScheduledJob] = build_default_jobs()
_scheduler_task: asyncio.Task[None] | None = None


async def execute_job(job: ScheduledJob) -> ScheduledJob:
    """Execute a scheduled job against its target microservice and publish a Kafka event."""
    now = datetime.now(timezone.utc)
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            if job.job_type in ("morning_brief", "ops_run"):
                prompt = str(
                    job.payload.get("prompt")
                    or "הכן לי בריף בוקר מהמיילים, הדרייב ו-GitHub, והצע פעולות נדרשות."
                )
                resp = await client.post(
                    f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run",
                    json={"prompt": prompt},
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
                resp = await client.post(
                    f"{settings.rag_service_url.rstrip('/')}/api/v1/rag/ingest",
                    json=ingest_payload,
                )
                resp.raise_for_status()
                raw_result = resp.json()
            else:
                raise ValueError(f"Unsupported job_type: {job.job_type}")

        job.last_run_at = now
        job.last_status = "succeeded"
        job.last_result = raw_result if isinstance(raw_result, dict) else {"result": raw_result}
    except Exception as exc:
        logger.warning("Scheduled job '%s' failed: %s", job.job_id, exc)
        job.last_run_at = now
        job.last_status = "failed"
        job.last_result = {"error": str(exc)}

    await event_bus.publish(
        topic=TOPIC_SCHEDULER_JOB_EXECUTED,
        event_type="scheduler.job.executed",
        key=job.job_id,
        payload={
            "job_id": job.job_id,
            "name": job.name,
            "job_type": job.job_type,
            "status": job.last_status,
            "executed_at": job.last_run_at.isoformat() if job.last_run_at else None,
            "result": job.last_result,
        },
    )
    return job


async def _scheduler_loop() -> None:
    try:
        while True:
            now = datetime.now(timezone.utc)
            for job in list(jobs_store.values()):
                if not job.enabled:
                    continue
                is_due = (
                    job.last_run_at is None
                    or (now - job.last_run_at).total_seconds() >= job.interval_minutes * 60
                )
                if is_due:
                    await execute_job(job)
            await asyncio.sleep(30)
    except asyncio.CancelledError:
        pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _scheduler_task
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
    description="Scheduled automation service for Morning Brief and Google Drive -> RAG sync",
    lifespan=lifespan,
)
register_error_handlers(app, settings.service_name)
register_observability(app, settings.service_name)


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": settings.service_name,
        "status": "ok",
        "kafka_enabled": settings.kafka_enabled,
        "scheduler_auto_start": settings.scheduler_auto_start,
        "jobs_count": len(jobs_store),
    }


@app.get("/api/v1/scheduler/jobs", response_model=list[ScheduledJob])
def list_jobs() -> list[ScheduledJob]:
    return list(jobs_store.values())


@app.post("/api/v1/scheduler/jobs", response_model=ScheduledJob)
def create_job(req: CreateScheduledJobRequest) -> ScheduledJob:
    if req.job_id in jobs_store:
        raise HTTPException(status_code=409, detail=f"Job '{req.job_id}' already exists")
    job = ScheduledJob(**req.model_dump())
    jobs_store[job.job_id] = job
    return job


@app.post("/api/v1/scheduler/jobs/{job_id}/trigger", response_model=ScheduledJob)
async def trigger_job(job_id: str) -> ScheduledJob:
    job = jobs_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return await execute_job(job)


@app.delete("/api/v1/scheduler/jobs/{job_id}")
def delete_job(job_id: str) -> dict[str, Any]:
    if job_id not in jobs_store:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    del jobs_store[job_id]
    return {"deleted": True, "job_id": job_id}

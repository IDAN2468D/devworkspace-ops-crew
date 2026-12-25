import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from services.scheduler_service.config import get_scheduler_settings
from services.scheduler_service.db import init_scheduler_db
from services.scheduler_service.deals_hot_job import register_deals_hot_jobs
from services.scheduler_service.deals_watch_job import register_deals_watch_jobs
from services.scheduler_service.il_lifeops_jobs import register_il_lifeops_jobs
from services.scheduler_service.lifeops_jobs import (
    LIFEOPS_JOB_TYPES,
    build_lifeops_jobs,
    dispatch_lifeops_job,
    register_lifeops_jobs,
)
from services.scheduler_service.routers.jobs import (
    create_job,
    delete_job,
    health,
    list_job_runs,
    list_jobs,
    trigger_job,
)
from services.scheduler_service.routers.jobs import (
    router as jobs_router,
)
from services.scheduler_service.schemas import (
    CreateScheduledJobPayload,
    JobRunResponse,
    ScheduledJobResponse,
)
from services.scheduler_service.schemas import (
    ensure_utc as _ensure_utc,
)
from services.scheduler_service.schemas import (
    model_to_job as _model_to_job,
)
from services.scheduler_service.schemas import (
    model_to_run as _model_to_run,
)
from services.scheduler_service.schemas import (
    resolve_tenant_id as _resolve_tenant_id,
)
from services.scheduler_service.services.runner import (
    event_bus,
    execute_job,
    is_job_due,
)
from services.scheduler_service.services.runner import (
    scheduler_loop as _scheduler_loop,
)
from services.scheduler_service.services.store import (
    PersistentJobsStore,
    build_default_jobs,
    jobs_store,
    seed_default_jobs_if_empty,
)
from shared.errors import register_error_handlers
from shared.observability import register_observability
from shared.tracing import init_tracing

settings = get_scheduler_settings()
_scheduler_task: asyncio.Task[None] | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _scheduler_task
    init_scheduler_db()
    seed_default_jobs_if_empty()
    await event_bus.start_producer()
    if settings.scheduler_auto_start:
        register_lifeops_jobs()
        register_il_lifeops_jobs()
        register_deals_watch_jobs()
        register_deals_hot_jobs()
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
app.include_router(jobs_router)

__all__ = [
    "CreateScheduledJobPayload",
    "JobRunResponse",
    "LIFEOPS_JOB_TYPES",
    "PersistentJobsStore",
    "ScheduledJobResponse",
    "_ensure_utc",
    "_model_to_job",
    "_model_to_run",
    "_resolve_tenant_id",
    "_scheduler_loop",
    "app",
    "build_default_jobs",
    "build_lifeops_jobs",
    "create_job",
    "delete_job",
    "dispatch_lifeops_job",
    "event_bus",
    "execute_job",
    "health",
    "httpx",
    "is_job_due",
    "jobs_store",
    "list_job_runs",
    "list_jobs",
    "register_lifeops_jobs",
    "seed_default_jobs_if_empty",
    "settings",
    "trigger_job",
]

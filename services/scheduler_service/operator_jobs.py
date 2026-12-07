"""Proactive 24/7 Operator Mode scheduled jobs (Phase 7 — all 5 proactive workflows)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings, get_scheduler_settings
from services.scheduler_service.operator_handlers import (
    export_dlq_eval_scenarios,
    run_daily_cve_sweep,
    run_post_deploy_canary,
    run_pre_meeting_dossier,
    run_weekly_dlq_postmortem,
)
from services.scheduler_service.schemas import ScheduledJobResponse
from services.scheduler_service.services.store import jobs_store
from shared.events import TOPIC_SRE_INCIDENT_DIAGNOSED, KafkaEventBus

logger = logging.getLogger(__name__)

OPERATOR_SWEEP_JOB_ID = "operator_sweep_15m"
PRE_MEETING_DOSSIER_JOB_ID = "pre_meeting_dossier"
WEEKLY_DLQ_POSTMORTEM_JOB_ID = "weekly_dlq_postmortem"
DAILY_CVE_SWEEP_JOB_ID = "daily_cve_sweep"
POST_DEPLOY_CANARY_JOB_ID = "post_deploy_canary"

OPERATOR_JOB_TYPES: tuple[str, ...] = (
    "operator_sweep",
    "pre_meeting_dossier",
    "weekly_dlq_postmortem",
    "daily_cve_sweep",
    "post_deploy_canary",
)
_SWEEP_TARGETS: tuple[tuple[str, str], ...] = (
    ("ops-agent-service", "ops_agent_service_url"),
    ("rag-service", "rag_service_url"),
    ("hitl-service", "hitl_service_url"),
    ("notification-service", "notification_service_url"),
)


def build_operator_jobs() -> dict[str, ScheduledJobResponse]:
    """Return all 5 Phase 7 proactive operator job definitions."""
    return {
        OPERATOR_SWEEP_JOB_ID: ScheduledJobResponse(
            job_id=OPERATOR_SWEEP_JOB_ID, name="24/7 Operator Sweep (15m)", job_type="operator_sweep",
            interval_minutes=15, cron_expression="*/15 * * * *", enabled=True,
            payload={"dlq_alert_threshold": 1, "auto_investigate": True, "use_mock": False},
        ),
        PRE_MEETING_DOSSIER_JOB_ID: ScheduledJobResponse(
            job_id=PRE_MEETING_DOSSIER_JOB_ID, name="Pre-Meeting Context Dossier (30m before)",
            job_type="pre_meeting_dossier", interval_minutes=30, cron_expression="*/30 * * * *",
            enabled=True, payload={"lead_minutes": 30, "use_mock": False},
        ),
        WEEKLY_DLQ_POSTMORTEM_JOB_ID: ScheduledJobResponse(
            job_id=WEEKLY_DLQ_POSTMORTEM_JOB_ID, name="Weekly DLQ & Postmortem Distillation",
            job_type="weekly_dlq_postmortem", interval_minutes=10080, cron_expression="0 9 * * 0",
            enabled=True, payload={"export_evals": True, "use_mock": False},
        ),
        DAILY_CVE_SWEEP_JOB_ID: ScheduledJobResponse(
            job_id=DAILY_CVE_SWEEP_JOB_ID, name="Daily CVE & Reachability Sweep",
            job_type="daily_cve_sweep", interval_minutes=1440, cron_expression="0 6 * * *",
            enabled=True, payload={"requirements_path": "requirements.txt", "live": True},
        ),
        POST_DEPLOY_CANARY_JOB_ID: ScheduledJobResponse(
            job_id=POST_DEPLOY_CANARY_JOB_ID, name="Post-Deploy Canary Verification (10m)",
            job_type="post_deploy_canary", interval_minutes=10, cron_expression="*/10 * * * *",
            enabled=True, payload={"service_name": "ops-agent-service", "max_error_rate": 0.05, "use_mock": False},
        ),
    }


def register_operator_jobs(store: Any | None = None) -> list[str]:
    """Register missing proactive operator jobs into the scheduler store without overwriting edits."""
    target_store = store if store is not None else jobs_store
    registered: list[str] = []
    for job_id, job in build_operator_jobs().items():
        if job_id not in target_store:
            target_store[job_id] = job
            registered.append(job_id)
    return registered


async def _check_services_health(
    client: httpx.AsyncClient | None, cfg: SchedulerSettings, payload: dict[str, Any]
) -> tuple[dict[str, str], str]:
    if isinstance(payload.get("mock_services"), dict):
        return {str(k): str(v) for k, v in payload["mock_services"].items()}, "mock"
    if payload.get("use_mock") or client is None:
        return {name: "ok" for name, _ in _SWEEP_TARGETS}, "mock"
    statuses: dict[str, str] = {}
    for svc_name, url_attr in _SWEEP_TARGETS:
        base_url = str(getattr(cfg, url_attr, "")).rstrip("/")
        if not base_url:
            continue
        try:
            resp = await client.get(f"{base_url}/health", timeout=3.0)
            statuses[svc_name] = "ok" if resp.status_code == 200 else f"degraded_{resp.status_code}"
        except Exception:
            statuses[svc_name] = "unreachable"
    return statuses, "live"


async def _check_dlq_count(client: httpx.AsyncClient | None, payload: dict[str, Any]) -> int:
    if "mock_dlq_count" in payload:
        return max(0, int(payload["mock_dlq_count"]))
    if payload.get("use_mock") or client is None:
        return 0
    search_url = str(payload.get("search_service_url") or "http://search-service:8005").rstrip("/")
    try:
        resp = await client.get(f"{search_url}/api/v1/search/events", params={"topic": "ops.dlq", "q": "*", "size": 50}, timeout=3.0)
        if resp.status_code == 200 and isinstance(resp.json(), dict):
            data = resp.json()
            return int(data.get("total", len(data.get("hits") or [])))
    except Exception as exc:
        logger.debug("Operator sweep DLQ check skipped: %s", exc)
    return 0


async def run_operator_sweep(
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Execute the 15-minute 24/7 Operator Sweep across services, DLQ, and firing alerts."""
    cfg, job_payload = settings or get_scheduler_settings(), dict(payload or {})
    services_health, mode = await _check_services_health(client, cfg, job_payload)
    dlq_count = await _check_dlq_count(client, job_payload)
    firing_alerts = [a for a in (job_payload.get("mock_alerts") or []) if isinstance(a, dict)]
    unhealthy = [name for name, st in services_health.items() if st != "ok"]
    anomalies = bool(unhealthy or firing_alerts or dlq_count >= max(1, int(job_payload.get("dlq_alert_threshold", 1))))
    overall_status = "critical" if (firing_alerts or len(unhealthy) >= 2) else ("degraded" if anomalies else "healthy")

    escalation_triggered = False
    if anomalies and event_bus is not None:
        await event_bus.publish(
            topic=TOPIC_SRE_INCIDENT_DIAGNOSED,
            event_type="operator.sweep.anomaly",
            key=OPERATOR_SWEEP_JOB_ID,
            payload={"source": "operator_sweep_15m", "status": overall_status, "unhealthy_services": unhealthy, "dlq_count": dlq_count, "firing_alerts": firing_alerts},
        )
        escalation_triggered = True
    if anomalies and client is not None and not job_payload.get("use_mock") and job_payload.get("auto_investigate", True):
        ops_url = f"{cfg.ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
        prompt = f"Operator Sweep detected anomalies (status={overall_status}): unhealthy_services={unhealthy}, dlq_count={dlq_count}, firing_alerts={len(firing_alerts)}."
        try:
            resp = await client.post(ops_url, json={"prompt": prompt, "session_id": "operator-sweep-15m", "source": "operator_sweep"}, timeout=10.0)
            escalation_triggered = escalation_triggered or resp.is_success
        except Exception as exc:
            logger.warning("Operator sweep ops-agent escalation failed: %s", exc)

    return {
        "job": "operator_sweep", "job_id": OPERATOR_SWEEP_JOB_ID, "mode": mode, "checked_at": datetime.now(UTC).isoformat(),
        "status": overall_status, "services": services_health, "unhealthy_services": unhealthy,
        "dlq_count": dlq_count, "firing_alerts": firing_alerts, "anomalies_detected": anomalies, "escalation_triggered": escalation_triggered,
    }


async def dispatch_operator_job(
    job_type: str,
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Dispatch any of the 5 Phase 7 proactive operator workflows by job_type."""
    handlers = {
        "operator_sweep": run_operator_sweep,
        "pre_meeting_dossier": run_pre_meeting_dossier,
        "weekly_dlq_postmortem": run_weekly_dlq_postmortem,
        "daily_cve_sweep": run_daily_cve_sweep,
        "post_deploy_canary": run_post_deploy_canary,
    }
    handler = handlers.get(job_type)
    if handler is None:
        raise ValueError(f"Unsupported operator job_type: {job_type}")
    return await handler(client=client, payload=payload, settings=settings, event_bus=event_bus)


__all__ = [
    "DAILY_CVE_SWEEP_JOB_ID", "OPERATOR_JOB_TYPES", "OPERATOR_SWEEP_JOB_ID", "POST_DEPLOY_CANARY_JOB_ID",
    "PRE_MEETING_DOSSIER_JOB_ID", "WEEKLY_DLQ_POSTMORTEM_JOB_ID", "build_operator_jobs", "dispatch_operator_job",
    "export_dlq_eval_scenarios", "register_operator_jobs", "run_daily_cve_sweep", "run_operator_sweep",
    "run_post_deploy_canary", "run_pre_meeting_dossier", "run_weekly_dlq_postmortem",
]

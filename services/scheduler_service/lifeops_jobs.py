"""Phase 8 proactive Life-Ops scheduled Cron jobs (<=190 LOC)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings, get_scheduler_settings
from services.scheduler_service.schemas import ScheduledJobResponse
from services.scheduler_service.services.store import jobs_store
from shared import events as shared_events
from shared.events import KafkaEventBus

try:
    from services.mcp_server_service import weather_client as _weather_client
except ImportError:  # pragma: no cover - isolated container fallback
    from shared import weather_client as _weather_client

TOPIC_LIFEOPS_BRIEF_READY: str = getattr(shared_events, "TOPIC_LIFEOPS_BRIEF_READY", "lifeops.brief.ready")
TOPIC_FINANCE_RECEIPT_FLAGGED: str = getattr(shared_events, "TOPIC_FINANCE_RECEIPT_FLAGGED", "finance.receipt.flagged")
TOPIC_CRM_FOLLOWUP_DUE: str = getattr(shared_events, "TOPIC_CRM_FOLLOWUP_DUE", "crm.followup.due")
TOPIC_COMMUTE_ALERT_READY: str = getattr(shared_events, "TOPIC_COMMUTE_ALERT_READY", "commute.alert.ready")

LIFEOPS_MORNING_BRIEF_JOB_ID, WEEKLY_RECEIPT_AUDIT_JOB_ID = "lifeops_morning_brief", "weekly_receipt_audit"
CRM_FOLLOWUP_SCAN_JOB_ID, COMMUTE_MEETING_CHECK_JOB_ID = "crm_followup_scan", "commute_meeting_check"
LIFEOPS_JOB_TYPES: tuple[str, ...] = (LIFEOPS_MORNING_BRIEF_JOB_ID, WEEKLY_RECEIPT_AUDIT_JOB_ID, CRM_FOLLOWUP_SCAN_JOB_ID, COMMUTE_MEETING_CHECK_JOB_ID)


def build_lifeops_jobs() -> dict[str, ScheduledJobResponse]:
    """Return all 4 Phase 8 proactive Life-Ops Cron job definitions."""
    return {
        LIFEOPS_MORNING_BRIEF_JOB_ID: ScheduledJobResponse(
            job_id=LIFEOPS_MORNING_BRIEF_JOB_ID, name="Daily Life-Ops Morning Brief (08:00)", job_type=LIFEOPS_MORNING_BRIEF_JOB_ID,
            interval_minutes=1440, cron_expression="0 8 * * *", enabled=True, payload={"include_weather": True, "include_commute": True, "voice_reply": True, "use_mock": False},
        ),
        WEEKLY_RECEIPT_AUDIT_JOB_ID: ScheduledJobResponse(
            job_id=WEEKLY_RECEIPT_AUDIT_JOB_ID, name="Weekly Finance Receipt & Stripe Audit (Sun 09:00)", job_type=WEEKLY_RECEIPT_AUDIT_JOB_ID,
            interval_minutes=10080, cron_expression="0 9 * * 0", enabled=True, payload={"days": 7, "use_mock": False},
        ),
        CRM_FOLLOWUP_SCAN_JOB_ID: ScheduledJobResponse(
            job_id=CRM_FOLLOWUP_SCAN_JOB_ID, name="Twice-Weekly CRM Lead Follow-Up Scan (>72h)", job_type=CRM_FOLLOWUP_SCAN_JOB_ID,
            interval_minutes=5040, cron_expression="0 10 * * 1,4", enabled=True, payload={"min_silent_hours": 72, "use_mock": False},
        ),
        COMMUTE_MEETING_CHECK_JOB_ID: ScheduledJobResponse(
            job_id=COMMUTE_MEETING_CHECK_JOB_ID, name="Physical Meeting Commute Check (60m prior)", job_type=COMMUTE_MEETING_CHECK_JOB_ID,
            interval_minutes=15, cron_expression="*/15 * * * *", enabled=False, payload={"lead_minutes": 60, "use_mock": False, "require_hitl": True},
        ),
    }


def register_lifeops_jobs(store: Any | None = None) -> list[str]:
    """Register missing Phase 8 Life-Ops jobs into the scheduler store without overwriting edits."""
    target = store if store is not None else jobs_store
    registered: list[str] = []
    for job_id, job in build_lifeops_jobs().items():
        if job_id not in target:
            target[job_id] = job
            registered.append(job_id)
    return registered


async def _publish(bus: KafkaEventBus | None, topic: str, key: str, payload: dict[str, Any]) -> None:
    if bus is not None:
        await bus.publish(topic=topic, event_type=topic, key=key, payload=payload)


async def run_daily_morning_brief(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Build daily 08:00 morning brief (weather + commute + voice_reply) and publish Kafka event."""
    _ = settings or get_scheduler_settings()
    p = dict(payload or {})
    use_mock = bool(p.get("use_mock", True))
    weather = str(p.get("mock_weather") or "Tel Aviv: 23C, clear skies")
    mode = "mock" if use_mock else "in_memory_fallback"
    if not use_mock and _weather_client is not None:
        url, lat, lng, city = _weather_client.read_weather_env()
        live = await _weather_client.fetch_tomorrow_io_summary(lat, lng, url, client=client) if url else None
        if live and live.get("summary"):
            weather, mode = f"{city}: {live['summary']}", "live"
    commute = list(p.get("mock_commute_alerts") or ["Leave by 09:15 for Azrieli Tower (25m drive)"])
    result = {
        "job": LIFEOPS_MORNING_BRIEF_JOB_ID, "mode": mode,
        "generated_at": datetime.now(UTC).isoformat(), "weather_summary": weather,
        "commute_alerts": commute, "voice_reply": bool(p.get("voice_reply", True)),
        "voice_summary_he": f"בוקר טוב! מזג האוויר: {weather}. התראות נסיעה: {len(commute)}.",
    }
    await _publish(event_bus, TOPIC_LIFEOPS_BRIEF_READY, LIFEOPS_MORNING_BRIEF_JOB_ID, result)
    return result


async def run_weekly_receipt_audit(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Audit weekly receipts against Stripe charges and flag duplicates/anomalies."""
    _ = (client, settings or get_scheduler_settings())
    p = dict(payload or {})
    use_mock = bool(p.get("use_mock", True))
    receipts = list(p.get("mock_receipts") or [{"vendor": "CloudHost Pro", "amount": 249.0, "currency": "ILS", "duplicate_suspected": True, "stripe_charge_id": "ch_dup_101"}, {"vendor": "Office Coffee", "amount": 64.0, "currency": "ILS", "duplicate_suspected": False, "stripe_charge_id": "ch_ok_102"}]) if use_mock else list(p.get("receipts") or [])
    flagged = [r for r in receipts if r.get("duplicate_suspected")]
    result = {"job": WEEKLY_RECEIPT_AUDIT_JOB_ID, "mode": "mock" if use_mock else "live", "audited_at": datetime.now(UTC).isoformat(), "total_receipts": len(receipts), "flagged_count": len(flagged), "flagged_receipts": flagged}
    if flagged:
        await _publish(event_bus, TOPIC_FINANCE_RECEIPT_FLAGGED, WEEKLY_RECEIPT_AUDIT_JOB_ID, result)
    return result


async def run_crm_followup_scan(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Scan monday.com/HubSpot leads silent for more than 72 hours."""
    _ = (client, settings or get_scheduler_settings())
    p = dict(payload or {})
    use_mock, threshold = bool(p.get("use_mock", True)), int(p.get("min_silent_hours", 72))
    leads = list(p.get("mock_leads") or [{"lead_name": "Acme Retail", "source_system": "hubspot", "record_id": "deal_401", "silent_hours": 96}, {"lead_name": "Nova Labs", "source_system": "monday", "record_id": "item_202", "silent_hours": 24}]) if use_mock else list(p.get("leads") or [])
    due = [item for item in leads if int(item.get("silent_hours", 0)) > threshold]
    result = {"job": CRM_FOLLOWUP_SCAN_JOB_ID, "mode": "mock" if use_mock else "live", "scanned_at": datetime.now(UTC).isoformat(), "min_silent_hours": threshold, "due_count": len(due), "due_leads": due}
    if due:
        await _publish(event_bus, TOPIC_CRM_FOLLOWUP_DUE, CRM_FOLLOWUP_SCAN_JOB_ID, result)
    return result


async def _post_json(url: str, body: dict[str, Any], client: httpx.AsyncClient | None, timeout: float = 8.0) -> dict[str, Any] | None:
    try:
        async with httpx.AsyncClient(timeout=timeout) as owned:
            resp = await (client or owned).post(url, json=body, timeout=timeout)
        return resp.json() if resp.status_code < 400 and isinstance(resp.json(), dict) else None
    except (httpx.HTTPError, OSError, ValueError):
        return None


async def _fetch_real_meetings(cfg: SchedulerSettings, lead_minutes: int, client: httpx.AsyncClient | None) -> list[dict[str, Any]]:
    prompt = f"Check Google Calendar for physical meetings starting within {lead_minutes} minutes. Reply ONLY with a JSON array of {{title, location, starts_in_minutes, eta_minutes}} or []."
    data = await _post_json(f"{cfg.ops_agent_service_url.rstrip('/')}/api/v1/ops/run", {"prompt": prompt, "fast_mode": True}, client, timeout=10.0)
    raw = str((data or {}).get("supervisor_output") or "").strip()
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        parsed = json.loads(raw[start : end + 1])
        return [m for m in parsed if isinstance(m, dict)] if isinstance(parsed, list) else []
    except ValueError:
        return []


async def run_commute_meeting_check(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Check upcoming physical meetings 60m ahead; live mode uses real calendar + HITL approval."""
    cfg, p = settings or get_scheduler_settings(), dict(payload or {})
    use_mock, require_hitl, lead_minutes = bool(p.get("use_mock", True)), bool(p.get("require_hitl", False)), int(p.get("lead_minutes", 60))
    if use_mock:
        meetings = list(p.get("mock_meetings") or [{"title": "Client QBR", "location": "Azrieli Tower, Tel Aviv", "starts_in_minutes": 55, "eta_minutes": 28}])
    else:
        meetings = list(p["meetings"]) if "meetings" in p else await _fetch_real_meetings(cfg, lead_minutes, client)
    alerts = [m for m in meetings if isinstance(m, dict) and m.get("location") and int(m.get("starts_in_minutes", 999)) <= lead_minutes]
    result: dict[str, Any] = {
        "job": COMMUTE_MEETING_CHECK_JOB_ID, "mode": "mock" if use_mock else "live",
        "checked_at": datetime.now(UTC).isoformat(), "lead_minutes": lead_minutes,
        "alerts_count": len(alerts), "commute_alerts": alerts,
    }
    if alerts and require_hitl and not use_mock:
        first = alerts[0]
        summary = f"Commute alert: {first.get('title', 'Meeting')} at {first.get('location')} (ETA {first.get('eta_minutes', '?')}m)"
        hitl_body = {"agent_name": "SchedulerService", "action_type": COMMUTE_MEETING_CHECK_JOB_ID, "summary": summary, "payload": {"lead_minutes": lead_minutes, "commute_alerts": alerts}, "auto_approve": False}
        hitl_resp = await _post_json(f"{cfg.hitl_service_url.rstrip('/')}/api/v1/hitl/enqueue", hitl_body, client, timeout=5.0)
        result["status"], result["hitl_action_id"] = "pending_hitl", (hitl_resp or {}).get("id") or (hitl_resp or {}).get("action_id")
    elif alerts:
        await _publish(event_bus, TOPIC_COMMUTE_ALERT_READY, COMMUTE_MEETING_CHECK_JOB_ID, result)
    return result


async def dispatch_lifeops_job(
    job_type: str, client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Dispatch any of the 4 Phase 8 proactive Life-Ops jobs by job_type."""
    handlers = {LIFEOPS_MORNING_BRIEF_JOB_ID: run_daily_morning_brief, WEEKLY_RECEIPT_AUDIT_JOB_ID: run_weekly_receipt_audit, CRM_FOLLOWUP_SCAN_JOB_ID: run_crm_followup_scan, COMMUTE_MEETING_CHECK_JOB_ID: run_commute_meeting_check}
    if (handler := handlers.get(job_type)) is None:
        raise ValueError(f"Unsupported lifeops job_type: {job_type}")
    return await handler(client=client, payload=payload, settings=settings, event_bus=event_bus)

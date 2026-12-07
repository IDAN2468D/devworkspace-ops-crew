"""Phase 9 scheduled Cron jobs: market_watch_30m, weekly_cashflow_audit, morning_voice_briefing_0730."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings, get_scheduler_settings
from services.scheduler_service.schemas import ScheduledJobResponse
from services.scheduler_service.services.store import jobs_store
from shared import events as shared_events
from shared.events import KafkaEventBus
from shared.schemas_phase9 import CashflowVarianceReport, MarketQuote, VoiceBriefingPayload

TOPIC_MARKET_THRESHOLD_BREACHED: str = getattr(shared_events, "TOPIC_MARKET_THRESHOLD_BREACHED", "market.threshold.breached")
TOPIC_FINANCE_CASHFLOW_ANOMALY: str = getattr(shared_events, "TOPIC_FINANCE_CASHFLOW_ANOMALY", "finance.cashflow.anomaly")
TOPIC_OPS_VOICE_BRIEFING_READY: str = getattr(shared_events, "TOPIC_OPS_VOICE_BRIEFING_READY", "ops.voice.briefing.ready")

MARKET_WATCH_30M_JOB_ID = "market_watch_30m"
WEEKLY_CASHFLOW_AUDIT_JOB_ID = "weekly_cashflow_audit"
MORNING_VOICE_BRIEFING_JOB_ID = "morning_voice_briefing_0730"
PHASE9_JOB_TYPES: tuple[str, ...] = (MARKET_WATCH_30M_JOB_ID, WEEKLY_CASHFLOW_AUDIT_JOB_ID, MORNING_VOICE_BRIEFING_JOB_ID)
USD_TO_ILS_DEFAULT = 3.74


def build_phase9_jobs() -> dict[str, ScheduledJobResponse]:
    """Return all 3 Phase 9 Finance & Voice Briefing Cron job definitions."""
    watchlist = os.getenv("MARKET_WATCHLIST", "USDILS,NVDA,MSFT,BTCUSD")
    threshold_pct = float(os.getenv("MARKET_ALERT_THRESHOLD_PCT", "3.0"))
    briefing_cron = os.getenv("VOICE_BRIEFING_CRON", "30 7 * * 0-5")
    return {
        MARKET_WATCH_30M_JOB_ID: ScheduledJobResponse(
            job_id=MARKET_WATCH_30M_JOB_ID, name="Market & FX Watchlist Scan (30m)", job_type=MARKET_WATCH_30M_JOB_ID,
            interval_minutes=30, cron_expression="*/30 * * * *", enabled=True,
            payload={"watchlist": watchlist, "threshold_pct": threshold_pct, "use_mock": True},
        ),
        WEEKLY_CASHFLOW_AUDIT_JOB_ID: ScheduledJobResponse(
            job_id=WEEKLY_CASHFLOW_AUDIT_JOB_ID, name="Weekly Cashflow & Subscription Audit (Sun 09:00)", job_type=WEEKLY_CASHFLOW_AUDIT_JOB_ID,
            interval_minutes=10080, cron_expression="0 9 * * 0", enabled=True,
            payload={"baseline_ils": 10000.0, "variance_threshold_pct": 15.0, "use_mock": True},
        ),
        MORNING_VOICE_BRIEFING_JOB_ID: ScheduledJobResponse(
            job_id=MORNING_VOICE_BRIEFING_JOB_ID, name="Morning Hebrew Voice Briefing (07:30 Asia/Jerusalem)", job_type=MORNING_VOICE_BRIEFING_JOB_ID,
            interval_minutes=1440, cron_expression=briefing_cron, enabled=True,
            payload={"timezone": "Asia/Jerusalem", "city": "ראשון לציון", "use_mock": True},
        ),
    }


def register_phase9_jobs(store: Any | None = None) -> list[str]:
    """Register missing Phase 9 jobs into the scheduler store without overwriting edits."""
    target = store if store is not None else jobs_store
    registered: list[str] = []
    for job_id, job in build_phase9_jobs().items():
        if job_id not in target:
            target[job_id] = job
            registered.append(job_id)
    return registered


async def _publish(bus: KafkaEventBus | None, topic: str, key: str, payload: dict[str, Any]) -> None:
    if bus is not None:
        await bus.publish(topic=topic, event_type=topic, key=key, payload=payload)


async def run_market_watch_30m(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Check watchlist & USD/ILS FX rate; publish market.threshold.breached on >=3% or target crossing."""
    _ = (client, settings or get_scheduler_settings())
    p = dict(payload or {})
    now = datetime.now(UTC)
    threshold_pct = float(p.get("threshold_pct", os.getenv("MARKET_ALERT_THRESHOLD_PCT", "3.0")))
    targets = {str(k).upper(): float(v) for k, v in (p.get("target_thresholds") or {}).items()}
    raw_quotes = list(p.get("mock_quotes") or p.get("quotes") or [
        {"symbol": "USDILS", "asset_type": "fx", "price": USD_TO_ILS_DEFAULT, "change_pct_24h": 0.45, "currency": "ILS", "source": "in_memory_fallback", "as_of": now},
        {"symbol": "NVDA", "asset_type": "stock", "price": 142.5, "change_pct_24h": 1.85, "currency": "USD", "source": "in_memory_fallback", "as_of": now},
    ])
    quotes = [q if isinstance(q, MarketQuote) else MarketQuote.model_validate(q) for q in raw_quotes]
    breaches: list[dict[str, Any]] = []
    for q in quotes:
        sym, reasons = q.symbol.upper(), []
        if abs(q.change_pct_24h) >= threshold_pct:
            reasons.append(f"daily_change_pct ({q.change_pct_24h:+.2f}%) >= {threshold_pct:.1f}%")
        if sym in targets and q.price >= targets[sym]:
            reasons.append(f"target_crossed ({q.price} >= {targets[sym]})")
        if reasons:
            breaches.append({"symbol": sym, "asset_type": q.asset_type, "price": q.price, "change_pct_24h": q.change_pct_24h, "currency": q.currency, "reasons": reasons, "as_of": q.as_of.isoformat()})
    result = {"job": MARKET_WATCH_30M_JOB_ID, "checked_at": now.isoformat(), "threshold_pct": threshold_pct, "checked_count": len(quotes), "breaches_count": len(breaches), "breaches": breaches}
    for breach in breaches:
        await _publish(event_bus, TOPIC_MARKET_THRESHOLD_BREACHED, breach["symbol"], breach)
    return result


async def run_weekly_cashflow_audit(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Audit weekly cashflow variance (>15%) and duplicate subscriptions; publish finance.cashflow.anomaly."""
    _ = (client, settings or get_scheduler_settings())
    p = dict(payload or {})
    period = str(p.get("period") or datetime.now(UTC).strftime("%Y-%m"))
    baseline_ils = float(p.get("baseline_ils", 10000.0))
    variance_limit = float(p.get("variance_threshold_pct", 15.0))
    expenses = list(p.get("mock_expenses") or p.get("expenses") or [
        {"vendor": "CloudHost Pro", "amount": 2400.0, "currency": "ILS"},
        {"vendor": "SaaS Suite", "amount": 1800.0, "currency": "ILS"},
    ])
    seen: dict[tuple[str, float], int] = {}
    flagged: list[str] = []
    total_ils = 0.0
    for item in expenses:
        vendor, amount, curr = str(item.get("vendor", "Unknown")), float(item.get("amount", 0.0)), str(item.get("currency", "ILS")).upper()
        total_ils += amount * USD_TO_ILS_DEFAULT if curr == "USD" else amount
        key = (vendor.lower(), round(amount, 2))
        seen[key] = seen.get(key, 0) + 1
        if seen[key] == 2 or item.get("duplicate_suspected"):
            label = f"{vendor} ({amount:.2f} {curr})"
            if label not in flagged:
                flagged.append(label)
    variance_pct = round(((total_ils - baseline_ils) / baseline_ils) * 100.0, 2) if baseline_ils > 0 else 0.0
    anomaly = variance_pct > variance_limit or bool(flagged)
    action = f"Review {len(flagged)} duplicate subscriptions and {variance_pct:+.1f}% variance" if anomaly else "Cashflow within baseline."
    report = CashflowVarianceReport(period=period, total_spend_ils=round(total_ils, 2), baseline_ils=round(baseline_ils, 2), variance_pct=variance_pct, flagged_subscriptions=flagged, recommended_action=action)
    result = {"job": WEEKLY_CASHFLOW_AUDIT_JOB_ID, "audited_at": datetime.now(UTC).isoformat(), "anomaly_detected": anomaly, "report": report.model_dump(mode="json")}
    if anomaly:
        await _publish(event_bus, TOPIC_FINANCE_CASHFLOW_ANOMALY, period, report.model_dump(mode="json"))
    return result


async def run_morning_voice_briefing_0730(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Assemble Hebrew morning VoiceBriefingPayload and publish ops.voice.briefing.ready."""
    _ = (client, settings or get_scheduler_settings())
    p = dict(payload or {})
    date_iso = str(p.get("date_iso") or datetime.now(UTC).date().isoformat())
    city = str(p.get("city") or "ראשון לציון")
    weather_he = str(p.get("weather_summary_he") or f"{city}: 24 מעלות, בהיר ונעים")
    cal_count, prs_count, hitl_count = int(p.get("calendar_count", 3)), int(p.get("open_prs_count", 2)), int(p.get("pending_hitl_count", 1))
    usd_ils = float(p.get("usd_ils_rate", USD_TO_ILS_DEFAULT))
    script_he = str(p.get("script_he") or f"בוקר טוב! מזג האוויר ב{weather_he}. יש לך {cal_count} פגישות ביומן, {prs_count} בקשות PR פתוחות, שער הדולר עומד על {usd_ils:.2f} שקלים, ויש {hitl_count} פעולות הממתינות לאישור HITL.")
    briefing = VoiceBriefingPayload(date_iso=date_iso, weather_summary_he=weather_he, calendar_count=cal_count, open_prs_count=prs_count, usd_ils_rate=usd_ils, pending_hitl_count=hitl_count, script_he=script_he)
    dumped = briefing.model_dump(mode="json")
    await _publish(event_bus, TOPIC_OPS_VOICE_BRIEFING_READY, MORNING_VOICE_BRIEFING_JOB_ID, dumped)
    return {"job": MORNING_VOICE_BRIEFING_JOB_ID, "timezone": str(p.get("timezone") or "Asia/Jerusalem"), "briefing": dumped}


async def dispatch_phase9_job(
    job_type: str, client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    """Dispatch any of the 3 Phase 9 scheduled jobs by job_type."""
    handlers = {MARKET_WATCH_30M_JOB_ID: run_market_watch_30m, WEEKLY_CASHFLOW_AUDIT_JOB_ID: run_weekly_cashflow_audit, MORNING_VOICE_BRIEFING_JOB_ID: run_morning_voice_briefing_0730}
    if (handler := handlers.get(job_type)) is None:
        raise ValueError(f"Unsupported phase9 job_type: {job_type}")
    return await handler(client=client, payload=payload, settings=settings, event_bus=event_bus)

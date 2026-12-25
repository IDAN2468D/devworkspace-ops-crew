"""Phase 33 daily Hot Deals digest & back-in-stock check emitting `il.deals.hot.digest`."""

from __future__ import annotations

import os
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings, get_scheduler_settings
from services.scheduler_service.schemas import ScheduledJobResponse
from services.scheduler_service.services.store import jobs_store
from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_IL_DEALS_HOT_DIGEST
from shared.schemas_deals_il import is_allowed_deal_url

DEALS_HOT_JOB_ID = "il_deals_hot_digest"
DEALS_HOT_JOB_TYPES: tuple[str, ...] = (DEALS_HOT_JOB_ID,)


def _deals_service_url(settings: SchedulerSettings) -> tuple[str, float]:
    url = (
        os.getenv("IL_LIFEOPS_SERVICE_URL")
        or os.getenv("ISRAEL_LIFEOPS_SERVICE_URL")
        or getattr(settings, "il_lifeops_service_url", "http://israel-lifeops-service:8013")
    ).strip().rstrip("/")
    return url, max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "10.0")), 20.0))


def build_deals_hot_jobs() -> dict[str, ScheduledJobResponse]:
    """Return Phase 33 daily Hot Deals digest scheduled job (10:00)."""
    return {
        DEALS_HOT_JOB_ID: ScheduledJobResponse(
            job_id=DEALS_HOT_JOB_ID,
            name="Israel Daily Hot Deals Digest",
            job_type=DEALS_HOT_JOB_ID,
            interval_minutes=1440,
            cron_expression="0 10 * * *",
            enabled=True,
            payload={"category": "", "limit": 5, "tenant_id": "default"},
        )
    }


def register_deals_hot_jobs(store: Any | None = None) -> list[str]:
    """Register Phase 33 hot-deals job into scheduler store without overwriting edits."""
    target = store if store is not None else jobs_store
    return [jid for jid, job in build_deals_hot_jobs().items() if jid not in target and not target.__setitem__(jid, job)]


async def run_deals_hot_job(
    client: httpx.AsyncClient | None = None,
    payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None,
    event_bus: KafkaEventBus | None = None,
    *,
    fetch_fn: Any | None = None,
) -> dict[str, Any]:
    """Fetch curated Hot Deals, filter allowlisted URLs, and publish `il.deals.hot.digest`."""
    cfg = settings or get_scheduler_settings()
    p = dict(payload or {})
    category = str(p.get("category") or "")
    limit = max(1, min(int(p.get("limit") or 5), 10))
    tenant_id = str(p.get("tenant_id") or "default")
    if fetch_fn is not None:
        raw_items = await fetch_fn(category, limit, tenant_id)
    else:
        base_url, timeout = _deals_service_url(cfg)
        kw: dict[str, Any] = {"params": {"category": category, "limit": limit}, "headers": {"X-Tenant-ID": tenant_id}, "timeout": timeout}
        if client is not None:
            resp = await client.get(f"{base_url}/api/v1/il/deals/hot", **kw)
        else:
            async with httpx.AsyncClient(timeout=timeout) as hc:
                resp = await hc.get(f"{base_url}/api/v1/il/deals/hot", **kw)
        resp.raise_for_status()
        body = resp.json()
        raw_items = body if isinstance(body, list) else (body.get("items") or body.get("deals") or [])

    items = [item for item in raw_items if isinstance(item, dict) and is_allowed_deal_url(str(item.get("url") or ""))][:limit]
    back_in_stock_count = sum(1 for item in items if item.get("back_in_stock"))
    digest = {
        "job": DEALS_HOT_JOB_ID,
        "topic": TOPIC_IL_DEALS_HOT_DIGEST,
        "tenant_id": tenant_id,
        "category": category,
        "items": items,
        "count": len(items),
        "back_in_stock_count": back_in_stock_count,
    }
    if event_bus is not None and items:
        await event_bus.publish(topic=TOPIC_IL_DEALS_HOT_DIGEST, event_type=TOPIC_IL_DEALS_HOT_DIGEST, key=DEALS_HOT_JOB_ID, payload=digest)
    return digest


async def dispatch_deals_hot_job(
    job_type: str, client: httpx.AsyncClient | None, payload: dict[str, Any],
    settings: SchedulerSettings, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    if job_type == DEALS_HOT_JOB_ID:
        return await run_deals_hot_job(client=client, payload=payload, settings=settings, event_bus=event_bus)
    raise ValueError(f"Unsupported deals hot job_type: {job_type}")

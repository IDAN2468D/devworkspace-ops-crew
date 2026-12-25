"""Phase 32 scheduled job checking active deal watches and emitting `il.deals.price_drop`."""

from __future__ import annotations

import os
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings, get_scheduler_settings
from services.scheduler_service.schemas import ScheduledJobResponse
from services.scheduler_service.services.store import jobs_store
from shared.events import KafkaEventBus
from shared.events_topics import TOPIC_IL_DEALS_PRICE_DROP
from shared.schemas_deals_il import is_allowed_deal_url

DEALS_WATCH_JOB_ID = "il_deals_watchlist_check"
DEALS_JOB_TYPES: tuple[str, ...] = (DEALS_WATCH_JOB_ID,)
PRICE_DROP_RATIO = 0.10


def _deals_service_url(settings: SchedulerSettings) -> tuple[str, float]:
    url = (
        os.getenv("IL_LIFEOPS_SERVICE_URL")
        or os.getenv("ISRAEL_LIFEOPS_SERVICE_URL")
        or getattr(settings, "il_lifeops_service_url", "http://israel-lifeops-service:8013")
    ).strip().rstrip("/")
    return url, max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "8.0")), 15.0))


def build_deals_watch_jobs() -> dict[str, ScheduledJobResponse]:
    """Return Phase 32 hourly deal watchlist evaluation job."""
    return {DEALS_WATCH_JOB_ID: ScheduledJobResponse(job_id=DEALS_WATCH_JOB_ID, name="Israel Deals Watchlist Check", job_type=DEALS_WATCH_JOB_ID, interval_minutes=60, cron_expression="0 * * * *", enabled=True, payload={"tenant_id": "default"})}


def register_deals_watch_jobs(store: Any | None = None) -> list[str]:
    """Register Phase 32 deals watch job into scheduler store without overwriting edits."""
    target = store if store is not None else jobs_store
    added = [jid for jid, job in build_deals_watch_jobs().items() if jid not in target and not target.__setitem__(jid, job)]
    return added


def should_trigger_price_drop(total_ils: float, target_ils: float, last_best_ils: float | None = None) -> bool:
    """Return True when total_ils <= target_ils or dropped >= 10% below last_best_ils."""
    if total_ils <= target_ils:
        return True
    return bool(last_best_ils is not None and last_best_ils > 0 and (last_best_ils - total_ils) / last_best_ils >= PRICE_DROP_RATIO)


def _find_best_verified_offer(offers: list[dict[str, Any]]) -> dict[str, Any] | None:
    verified = [o for o in offers if isinstance(o, dict) and is_allowed_deal_url(str(o.get("url") or "")) and float(o.get("total_ils") or 0) > 0]
    return min(verified, key=lambda o: float(o["total_ils"])) if verified else None


async def _request_json(
    method: str, base_url: str, path: str, timeout: float, tenant_id: str,
    *, client: httpx.AsyncClient | None = None, json_body: dict[str, Any] | None = None, params: dict[str, Any] | None = None,
) -> Any:
    kw: dict[str, Any] = {"headers": {"X-Tenant-ID": tenant_id}, "json": json_body, "params": params, "timeout": timeout}
    if client is not None:
        resp = await client.request(method, f"{base_url}{path}", **kw)
    else:
        async with httpx.AsyncClient(timeout=timeout) as http_client:
            resp = await http_client.request(method, f"{base_url}{path}", **kw)
    resp.raise_for_status()
    return resp.json()


async def run_deals_watch_job(
    client: httpx.AsyncClient | None = None, payload: dict[str, Any] | None = None,
    settings: SchedulerSettings | None = None, event_bus: KafkaEventBus | None = None,
    *, watches: list[dict[str, Any]] | None = None, search_fn: Any | None = None, update_watch_fn: Any | None = None,
) -> dict[str, Any]:
    """Evaluate active deal watches and emit `il.deals.price_drop` on verified price drops."""
    base_url, timeout = _deals_service_url(settings or get_scheduler_settings())
    tenant_id = str((payload or {}).get("tenant_id") or "default")
    if watches is None:
        raw = await _request_json("GET", base_url, "/api/v1/il/deals/watches", timeout, tenant_id, client=client, params={"tenant_id": tenant_id})
        active_watches = [w for w in (raw if isinstance(raw, list) else (raw.get("watches") or [])) if w.get("active", True)]
    else:
        active_watches = [w for w in watches if w.get("active", True)]

    alerts: list[dict[str, Any]] = []
    for watch in active_watches:
        wid, w_tenant = str(watch.get("watch_id") or ""), str(watch.get("tenant_id") or tenant_id)
        if search_fn is not None:
            offers = await search_fn(watch)
        else:
            res = await _request_json("POST", base_url, "/api/v1/il/deals/search", timeout, w_tenant, client=client, json_body={"query": str(watch.get("query") or ""), "include_global": bool(watch.get("include_global", True)), "max_results": 10, "tenant_id": w_tenant})
            offers = list(res.get("offers") or []) if isinstance(res, dict) else []
        best = _find_best_verified_offer(offers)
        if best is None:
            continue
        total_ils, target_ils = float(best["total_ils"]), float(watch.get("target_ils") or 0.0)
        last_best = float(watch["last_best_ils"]) if watch.get("last_best_ils") is not None else None
        if should_trigger_price_drop(total_ils, target_ils, last_best):
            alert = {"watch_id": wid, "tenant_id": w_tenant, "chat_id": str(watch.get("chat_id") or ""), "query": str(watch.get("query") or ""), "store": str(best.get("store") or best.get("domain") or ""), "total_ils": total_ils, "target_ils": target_ils, "url": str(best["url"]), "vat_note": best.get("vat_note")}
            if event_bus is not None:
                await event_bus.publish(topic=TOPIC_IL_DEALS_PRICE_DROP, event_type=TOPIC_IL_DEALS_PRICE_DROP, key=wid or alert["query"], payload=alert)
            alerts.append(alert)
        if update_watch_fn is not None:
            update_watch_fn(wid, total_ils, str(best.get("store") or ""), str(best["url"]))
    return {"job": DEALS_WATCH_JOB_ID, "topic": TOPIC_IL_DEALS_PRICE_DROP, "checked": len(active_watches), "alerts_emitted": len(alerts), "alerts": alerts}


async def dispatch_deals_job(
    job_type: str, client: httpx.AsyncClient | None, payload: dict[str, Any],
    settings: SchedulerSettings, event_bus: KafkaEventBus | None = None,
) -> dict[str, Any]:
    if job_type == DEALS_WATCH_JOB_ID:
        return await run_deals_watch_job(client=client, payload=payload, settings=settings, event_bus=event_bus)
    raise ValueError(f"Unsupported deals job_type: {job_type}")

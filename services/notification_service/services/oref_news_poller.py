"""Optional anti-spam background RSS poller for Telegram `/oref news`."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from typing import Any

import httpx

logger = logging.getLogger(__name__)
MIN_POLL_INTERVAL_SECONDS = 180
DEFAULT_POLL_INTERVAL_SECONDS = 900
MAX_PUSH_PER_CYCLE = 5
MAX_SEEN_IDS = 300

_runtime_enabled: bool | None = None
_seeded: bool = False
_seen_order: deque[str] = deque(maxlen=MAX_SEEN_IDS)
_seen_set: set[str] = set()
_poller_task: asyncio.Task[None] | None = None


def reset_news_poller_state() -> None:
    """Reset in-memory poller state (tests and clean restarts)."""
    global _runtime_enabled, _seeded
    _runtime_enabled = None
    _seeded = False
    _seen_order.clear()
    _seen_set.clear()


def _record_seen(item_id: str) -> None:
    if item_id in _seen_set:
        return
    if len(_seen_order) >= MAX_SEEN_IDS:
        evicted = _seen_order.popleft()
        _seen_set.discard(evicted)
    _seen_order.append(item_id)
    _seen_set.add(item_id)


def _interval_seconds(settings_obj: Any = None) -> int:
    raw = int(getattr(settings_obj, "oref_news_poll_interval_seconds", DEFAULT_POLL_INTERVAL_SECONDS) or DEFAULT_POLL_INTERVAL_SECONDS)
    return max(MIN_POLL_INTERVAL_SECONDS, raw)


def is_news_auto_enabled(settings_obj: Any = None) -> bool:
    if _runtime_enabled is not None:
        return _runtime_enabled
    return bool(getattr(settings_obj, "oref_news_auto_enabled", False))


def get_news_poller_status(settings_obj: Any = None) -> dict[str, Any]:
    from services.notification_service.services.oref_news import parse_feeds_config

    feeds = parse_feeds_config(str(getattr(settings_obj, "oref_news_feeds_json", "") or ""))
    return {
        "enabled": is_news_auto_enabled(settings_obj),
        "interval_seconds": _interval_seconds(settings_obj),
        "sources_count": len(feeds),
        "seen_count": len(_seen_order),
        "seeded": _seeded,
    }


def set_news_auto_enabled(enabled: bool, settings_obj: Any = None) -> None:
    global _runtime_enabled
    _runtime_enabled = bool(enabled)
    if enabled:
        start_news_poller(settings_obj)
    else:
        task = _poller_task
        if task is not None and not task.done():
            task.cancel()


async def poll_news_once(
    *,
    settings_obj: Any = None,
    send_fn: Any | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Run one poll cycle; first run silently seeds seen cache to prevent startup spam."""
    global _seeded
    from services.notification_service.services.oref_commands import _send_html
    from services.notification_service.services.oref_news import (
        fetch_news_digest,
        format_news_html_card,
    )

    digest = await fetch_news_digest(settings_obj=settings_obj, mode="security", max_items=15, transport=transport)
    items = digest.get("items") or []
    if not _seeded:
        for item in items:
            _record_seen(str(item.get("id") or item.get("link") or ""))
        _seeded = True
        return {"ok": True, "action": "seeded", "seeded_count": len(items), "sent_count": 0}

    fresh: list[dict[str, Any]] = []
    for item in items:
        key = str(item.get("id") or item.get("link") or "")
        if key and key not in _seen_set:
            fresh.append(item)
            _record_seen(key)
    batch = fresh[:MAX_PUSH_PER_CYCLE]
    if not batch:
        return {"ok": True, "action": "no_new_items", "sent_count": 0}

    chat_id = str(getattr(settings_obj, "telegram_chat_id", "") or "").strip()
    if chat_id:
        card = format_news_html_card(
            {**digest, "items": batch},
            heading="📰 <b>מבזק חדשות חדש — פיקוד העורף והמצב</b>",
        )
        await _send_html(chat_id, card, send_fn=send_fn)
    return {"ok": True, "action": "sent", "sent_count": len(batch)}


async def _poll_loop(settings_obj: Any) -> None:
    while True:
        try:
            if is_news_auto_enabled(settings_obj):
                await poll_news_once(settings_obj=settings_obj)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Oref news poll cycle failed: %s", type(exc).__name__)
        await asyncio.sleep(_interval_seconds(settings_obj))


def start_news_poller(settings_obj: Any = None) -> None:
    global _poller_task
    from services.notification_service.services.dispatcher import settings as default_settings

    cfg = settings_obj or default_settings
    if not is_news_auto_enabled(cfg):
        return
    if _poller_task is not None and not _poller_task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    _poller_task = loop.create_task(_poll_loop(cfg), name="oref-news-poller")


async def stop_news_poller() -> None:
    global _poller_task
    task = _poller_task
    _poller_task = None
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


__all__ = [
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "MAX_PUSH_PER_CYCLE",
    "MIN_POLL_INTERVAL_SECONDS",
    "get_news_poller_status",
    "is_news_auto_enabled",
    "poll_news_once",
    "reset_news_poller_state",
    "set_news_auto_enabled",
    "start_news_poller",
    "stop_news_poller",
]

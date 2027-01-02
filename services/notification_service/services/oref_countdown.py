"""Phase 45: Live 600s Telegram editMessageText shelter countdown manager."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx

from shared.oref_migun_data import format_migun_label_he
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, OrefCountdownState, mask_chat_id

logger = logging.getLogger(__name__)
_BOT_TOKEN_RE = re.compile(r"/bot[^/\s'\"?]+/")
DEFAULT_COUNTDOWN_SECONDS, DEFAULT_EDIT_INTERVAL_SECONDS, _MAX_RETRY_AFTER = 600, 15.0, 120.0
EditFn = Callable[[str, int, str], Awaitable[dict[str, Any] | bool | None]]
SleepFn = Callable[[float], Awaitable[None]]
ClockFn = Callable[[], float]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).isoformat()


def _default_interval_seconds() -> float:
    raw = os.getenv("OREF_COUNTDOWN_EDIT_INTERVAL_SECONDS", "")
    if raw:
        try: return max(1.0, float(raw))  # noqa: E701
        except ValueError: pass  # noqa: E701
    try:
        from services.notification_service.services.dispatcher import settings
        return max(1.0, float(getattr(settings, "oref_countdown_edit_interval_seconds", DEFAULT_EDIT_INTERVAL_SECONDS)))
    except Exception:
        return DEFAULT_EDIT_INTERVAL_SECONDS


def build_countdown_state(
    chat_id: str, message_id: int | None = None, *, total_seconds: int = DEFAULT_COUNTDOWN_SECONDS,
    countdown_id: str | None = None, now: float | None = None,
) -> OrefCountdownState:
    """Create a fresh active OrefCountdownState with masked chat_id."""
    cur, total = (time.time() if now is None else now), max(1, int(total_seconds))
    return OrefCountdownState(
        countdown_id=countdown_id or f"cd_{uuid4().hex[:8]}", chat_id_masked=mask_chat_id(chat_id),
        message_id=message_id, started_at=_iso(cur), shelter_exit_at=_iso(cur + total),
        countdown_total_seconds=total, remaining_seconds=total, status="active",
    )


def format_countdown_text(
    state: OrefCountdownState, *, cities: list[str] | None = None,
    threat_label_he: str = "", migun_seconds: int | None = None, reason: str = "",
) -> str:
    """Format an XSS-safe Telegram HTML countdown message for editMessageText."""
    mins, secs = divmod(max(0, int(state.remaining_seconds)), 60)
    city_txt = html.escape(", ".join((cities or [])[:8]) or "יישובים מנויים", quote=True)
    lines = [f"🚨 <b>{html.escape(threat_label_he or 'התרעת פיקוד העורף', quote=True)}</b> — {city_txt}"]
    if migun_seconds is not None:
        lines.append(f"• <b>זמן הגעה למרחב מוגן:</b> {html.escape(format_migun_label_he(migun_seconds), quote=True)}")
    if state.status == "cancelled":
        lbl = "סיום אירוע — ניתן לצאת מהמרחב המוגן" if reason == "all_clear" else "הספירה בוטלה"
        lines.append(f"• ✅ <b>{html.escape(lbl, quote=True)}</b>")
    elif state.status == "completed":
        lines.append("• ✅ <b>חלפו 10 דקות ללא התראה נוספת</b> — פעלו לפי הנחיות פיקוד העורף.")
    else:
        lines.append(f"• ⏳ <b>זמן שנותר במרחב המוגן:</b> <code>{mins:02d}:{secs:02d}</code>")
    lines.append(f"\n🛡️ <i>{html.escape(SAFETY_DISCLAIMER[:180], quote=True)}</i>")
    return "\n".join(lines)


async def _default_telegram_edit(chat_id: str, message_id: int, text: str) -> dict[str, Any]:
    try:
        from services.notification_service.services.dispatcher import settings
        bot_token = str(getattr(settings, "telegram_bot_token", "") or "").strip()
    except Exception:
        bot_token = ""
    if not bot_token or not message_id:
        return {"ok": True, "mode": "dry_run"}
    url = f"https://api.telegram.org/bot{bot_token}/editMessageText"
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
        if resp.status_code == 429:
            try: ra = float((resp.json().get("parameters") or {}).get("retry_after") or resp.headers.get("Retry-After") or 15.0)  # noqa: E701
            except Exception: ra = 15.0  # noqa: E701
            return {"ok": False, "status_code": 429, "retry_after": min(max(1.0, ra), _MAX_RETRY_AFTER)}
        resp.raise_for_status()
        return {"ok": True, "status_code": resp.status_code}
    except Exception as exc:
        err = _BOT_TOKEN_RE.sub("/bot<REDACTED>/", str(exc))
        logger.warning("Countdown editMessageText failed chat=%s err=%s", mask_chat_id(chat_id), err)
        return {"ok": False, "error": err}


class OrefCountdownManager:
    """Tracks active 600s Telegram shelter countdowns with 429 Retry-After backoff."""

    def __init__(self) -> None:
        self._active: dict[str, tuple[str, OrefCountdownState, dict[str, Any]]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self.updates_total: dict[str, int] = {"ok": 0, "rate_limited": 0, "error": 0, "cancelled": 0, "completed": 0}

    def get_active(self, chat_id: str | None = None) -> list[OrefCountdownState]:
        masked = mask_chat_id(chat_id) if chat_id is not None else None
        return [st.model_copy() for _, st, _ in self._active.values() if st.status == "active" and (masked is None or st.chat_id_masked == masked)]

    async def _apply_edit(self, chat_id: str, state: OrefCountdownState, meta: dict[str, Any], edit_fn: EditFn, now: float, reason: str = "") -> float:
        text = format_countdown_text(state, cities=meta.get("cities"), threat_label_he=str(meta.get("threat_label_he") or ""), migun_seconds=meta.get("migun_seconds"), reason=reason)
        state.last_edited_at = _iso(now)
        if state.message_id is None:
            return 0.0
        res = await edit_fn(chat_id, state.message_id, text)
        if isinstance(res, dict) and res.get("status_code") == 429:
            self.updates_total["rate_limited"] += 1
            wait_s = min(max(1.0, float(res.get("retry_after") or 15.0)), _MAX_RETRY_AFTER)
            logger.info("Countdown 429 Retry-After=%.1fs chat=%s", wait_s, state.chat_id_masked)
            return wait_s
        self.updates_total["error" if (res is False or (isinstance(res, dict) and not res.get("ok", True))) else "ok"] += 1
        return 0.0

    async def _run_loop(self, chat_id: str, state: OrefCountdownState, meta: dict[str, Any], interval: float, edit_fn: EditFn, sleep_fn: SleepFn, clock_fn: ClockFn) -> None:
        end_ts = clock_fn() + state.remaining_seconds
        try:
            while state.status == "active":
                rem = max(0, int(round(end_ts - clock_fn())))
                state.remaining_seconds = rem
                if rem <= 0:
                    state.status = "completed"
                    self.updates_total["completed"] += 1
                    await self._apply_edit(chat_id, state, meta, edit_fn, clock_fn())
                    break
                retry_wait = await self._apply_edit(chat_id, state, meta, edit_fn, clock_fn())
                await sleep_fn(min(max(interval, retry_wait), max(0.0, end_ts - clock_fn()) or interval))
        finally:
            self._tasks.pop(state.countdown_id, None)
            if state.status != "active":
                self._active.pop(state.countdown_id, None)

    async def start(
        self, chat_id: str, message_id: int | None = None, *, cities: list[str] | None = None,
        threat_category: str = "rockets", threat_label_he: str = "", migun_seconds: int | None = None,
        is_pre_alert: bool = False, is_all_clear: bool = False, total_seconds: int = DEFAULT_COUNTDOWN_SECONDS,
        edit_interval_seconds: float | None = None, edit_fn: EditFn | None = None, sleep_fn: SleepFn | None = None,
        clock_fn: ClockFn | None = None, wait: bool = False,
    ) -> OrefCountdownState | None:
        """Start a shelter countdown unless the alert is pre_alert or all_clear."""
        if is_pre_alert or is_all_clear or threat_category in ("pre_alert", "pre_alert_update", "all_clear"):
            logger.debug("Skipping countdown for %s chat=%s", threat_category, mask_chat_id(chat_id))
            return None
        clk, slp, edt = (clock_fn or time.time), (sleep_fn or asyncio.sleep), (edit_fn or _default_telegram_edit)
        interval = max(0.01, float(edit_interval_seconds if edit_interval_seconds is not None else _default_interval_seconds()))
        state = build_countdown_state(chat_id, message_id, total_seconds=total_seconds, now=clk())
        meta = {"cities": list(cities or []), "threat_label_he": threat_label_he, "migun_seconds": migun_seconds, "edit_fn": edt, "clock_fn": clk}
        self._active[state.countdown_id] = (chat_id, state, meta)
        coro = self._run_loop(chat_id, state, meta, interval, edt, slp, clk)
        await coro if wait else self._tasks.__setitem__(state.countdown_id, asyncio.create_task(coro))
        return state

    async def cancel(self, chat_id: str, *, countdown_id: str | None = None, reason: str = "all_clear") -> list[OrefCountdownState]:
        """Immediately cancel matching active countdowns and update their Telegram message."""
        cancelled, target_mask = [], mask_chat_id(chat_id)
        for cid in list(self._active):
            c_chat, state, meta = self._active[cid]
            if (countdown_id and cid != countdown_id) or (not countdown_id and c_chat != chat_id and state.chat_id_masked != target_mask):
                continue
            state.status, state.remaining_seconds = "cancelled", 0
            self.updates_total["cancelled"] += 1
            task = self._tasks.pop(cid, None)
            if task and not task.done():
                task.cancel()
                try: await task  # noqa: E701
                except asyncio.CancelledError: pass  # noqa: E701
            await self._apply_edit(c_chat, state, meta, meta["edit_fn"], meta["clock_fn"](), reason=reason)
            self._active.pop(cid, None)
            cancelled.append(state)
        return cancelled


default_countdown_manager = OrefCountdownManager()
async def start_countdown(chat_id: str, message_id: int | None = None, **kwargs: Any) -> OrefCountdownState | None:
    return await default_countdown_manager.start(chat_id, message_id, **kwargs)

async def cancel_countdown(chat_id: str, *, countdown_id: str | None = None, reason: str = "all_clear") -> list[OrefCountdownState]:
    return await default_countdown_manager.cancel(chat_id, countdown_id=countdown_id, reason=reason)

def get_countdown_metrics() -> dict[str, int]:
    return dict(default_countdown_manager.updates_total)

__all__ = ["DEFAULT_COUNTDOWN_SECONDS", "DEFAULT_EDIT_INTERVAL_SECONDS", "OrefCountdownManager", "build_countdown_state", "cancel_countdown", "default_countdown_manager", "format_countdown_text", "get_countdown_metrics", "start_countdown"]

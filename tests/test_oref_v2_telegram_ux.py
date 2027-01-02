"""Offline deterministic tests for Phase 45 Telegram UX, profiles, countdown, stats, drill & RTL maps."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from services.notification_service.routers.telegram_callbacks import (
    CALLBACK_PREFIXES,
    process_telegram_callback_query,
)
from services.notification_service.services import oref_map_render
from services.notification_service.services.oref_countdown import OrefCountdownManager
from services.notification_service.services.oref_drill import (
    handle_drill_command,
    reset_drill_rate_limiter,
)
from services.notification_service.services.oref_map import render_oref_map_png
from services.notification_service.services.oref_profiles import (
    handle_profile_command,
    is_within_quiet_hours,
    should_suppress_for_profile,
)
from services.notification_service.services.oref_stats import (
    compute_stats_summary,
    handle_stats_command,
    render_stats_chart_png,
)
from shared.schemas_phase45_oref import (
    FORBIDDEN,
    OREF_DRILL_RATE_LIMITED,
    OREF_PROFILE_NOT_FOUND,
    QuietHoursConfig,
    SubscriptionProfile,
    mask_chat_id,
)


def test_profiles_quiet_hours_and_override_categories() -> None:
    prof = SubscriptionProfile(
        profile_id="prof_1", tenant_id="t1", chat_id="99887766", name="בית", cities=["תל אביב"],
        quiet_hours=QuietHoursConfig(enabled=True, start="23:00", end="07:00", timezone="Asia/Jerusalem"),
        quiet_override_categories=["rockets", "earthquake"],
    )
    night, day = datetime(2027, 1, 2, 0, 15, tzinfo=UTC), datetime(2027, 1, 2, 10, 0, tzinfo=UTC)
    assert is_within_quiet_hours(prof.quiet_hours, now=night) is True and is_within_quiet_hours(prof.quiet_hours, now=day) is False
    assert should_suppress_for_profile(prof, "pre_alert", now=night) is True
    assert should_suppress_for_profile(prof, "rockets", now=night) is False
    assert should_suppress_for_profile(prof, "earthquake", now=night) is False
    assert should_suppress_for_profile(prof, "pre_alert", now=day) is False


@pytest.mark.asyncio
async def test_profile_command_404_and_rbac() -> None:
    sent: list[str] = []

    async def fake_send(_cid: str, text: str, **_kw: Any) -> None:
        sent.append(text)

    r_denied = await handle_profile_command("99887766", "create בית תלאביב", user_role="viewer", send_fn=fake_send)
    assert r_denied["ok"] is False and r_denied["status_code"] == 403
    tr = httpx.MockTransport(lambda _r: httpx.Response(404, json={"ok": False, "error_code": OREF_PROFILE_NOT_FOUND}))
    res = await handle_profile_command("99887766", "show missing", user_role="admin", send_fn=fake_send, transport=tr)
    assert res["ok"] is False and res["status_code"] == 404 and res["error_code"] == OREF_PROFILE_NOT_FOUND
    assert OREF_PROFILE_NOT_FOUND in sent[-1]


@pytest.mark.asyncio
async def test_countdown_skip_pre_alert_429_retry_and_cancel_on_all_clear() -> None:
    mgr = OrefCountdownManager()
    assert await mgr.start("12345678", 10, is_pre_alert=True, threat_category="pre_alert") is None
    assert await mgr.start("12345678", 11, is_all_clear=True, threat_category="all_clear") is None
    edits, sleeps, clock = [], [], [1000.0]

    async def fake_edit(cid: str, mid: int, text: str) -> dict[str, Any]:
        edits.append((cid, mid, text))
        return {"ok": False, "status_code": 429, "retry_after": 22.0} if len(edits) == 1 else {"ok": True}

    async def fake_sleep(sec: float) -> None:
        sleeps.append(sec)
        clock[0] += max(sec, 15.0)

    state = await mgr.start(
        "99887766", 4821, cities=["שדרות"], threat_label_he="ירי רקטות וטילים", migun_seconds=15,
        total_seconds=30, edit_interval_seconds=15.0, edit_fn=fake_edit, sleep_fn=fake_sleep, clock_fn=lambda: clock[0], wait=True,
    )
    assert state is not None and state.chat_id_masked == mask_chat_id("99887766") == "****7766"
    assert state.status == "completed" and sleeps[0] == 22.0
    assert mgr.updates_total["rate_limited"] == 1 and mgr.updates_total["completed"] == 1

    cancel_edits, gate = [], asyncio.Event()

    async def _c_edit(_c: str, _m: int, txt: str) -> dict[str, Any]:
        cancel_edits.append(txt)
        return {"ok": True}

    async def _hold(_s: float) -> None:
        await gate.wait()

    active = await mgr.start("99887766", 555, cities=["תל אביב"], total_seconds=600, edit_fn=_c_edit, sleep_fn=_hold, wait=False)
    await asyncio.sleep(0.01)
    assert active is not None and len(mgr.get_active("99887766")) == 1
    cancelled = await mgr.cancel("99887766", reason="all_clear")
    assert len(cancelled) == 1 and cancelled[0].status == "cancelled" and "סיום אירוע" in cancel_edits[-1]


@pytest.mark.asyncio
async def test_stats_summary_png_and_command() -> None:
    now = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
    alerts = [
        {"alert_date": (now - timedelta(days=1)).replace(hour=21).isoformat(), "threat_category": "rockets", "cities": ["אשדוד"]},
        {"alert_date": (now - timedelta(days=2)).replace(hour=21).isoformat(), "threat_category": "rockets", "cities": ["אשדוד"]},
        {"alert_date": (now - timedelta(days=3)).replace(hour=7).isoformat(), "threat_category": "uav_aircraft", "cities": ["חיפה"]},
        {"alert_date": (now - timedelta(days=1)).isoformat(), "threat_category": "rockets", "cities": ["אשדוד"], "is_drill": True},
        {"alert_date": (now - timedelta(days=10)).isoformat(), "threat_category": "rockets", "cities": ["שדרות"]},
        {"alert_date": (now - timedelta(days=11)).isoformat(), "threat_category": "rockets", "cities": ["שדרות"]},
    ]
    summary = compute_stats_summary(alerts, window_days=7, now=now)
    assert summary["total_alerts"] == 3 and summary["previous_window_alerts"] == 2
    assert summary["weekly_delta_pct"] == 50.0 and summary["peak_hours"][0] == {"hour": 21, "count": 2}
    png = render_stats_chart_png(summary)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 2000
    sent: list[str] = []

    async def fake_send(_cid: str, text: str, **_kw: Any) -> None:
        sent.append(text)

    res = await handle_stats_command("c1", "7", send_fn=fake_send, transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=summary)))
    assert res["ok"] is True and res["chart_bytes"] > 2000 and "+50.0%" in sent[-1]


@pytest.mark.asyncio
async def test_drill_command_rbac_rate_limit_and_report() -> None:
    reset_drill_rate_limiter()
    sent: list[str] = []

    async def fake_send(_cid: str, text: str, **_kw: Any) -> None:
        sent.append(text)

    r_view = await handle_drill_command("c-drill", "ראשון לציון", user_role="viewer", send_fn=fake_send)
    assert r_view["ok"] is False and r_view["status_code"] == 403 and r_view["error_code"] == FORBIDDEN
    for _ in range(3):
        r_ok = await handle_drill_command("c-drill", "ראשון לציון", user_role="operator", send_fn=fake_send)
        assert r_ok["ok"] is True and r_ok["is_drill"] is True and r_ok["data"]["waves_sent"] == 2
        assert r_ok["data"]["all_clear_sent"] is True and r_ok["data"]["latency_ms"]["total_e2e_ms"] >= 0.0
    r_429 = await handle_drill_command("c-drill", "ראשון לציון", user_role="operator", send_fn=fake_send)
    assert r_429["ok"] is False and r_429["status_code"] == 429 and r_429["error_code"] == OREF_DRILL_RATE_LIMITED
    reset_drill_rate_limiter()


def test_rtl_map_ascii_fallback_auto_zoom_and_threat_color(monkeypatch: pytest.MonkeyPatch) -> None:
    style = oref_map_render.resolve_threat_style(threat_category="uav_aircraft")
    assert style["map_color_hex"] == "#7C3AED" and style["rgb"] == (124, 58, 237)
    assert oref_map_render.shape_rtl_label("חיפה", "Haifa", rtl_ready=False) == "Haifa"
    bbox = oref_map_render.compute_auto_zoom_bbox(oref_map_render.resolve_points(["קריית שמונה", "נהריה"]), auto_zoom=True)
    assert bbox[0] > oref_map_render.DEFAULT_BBOX[0]
    monkeypatch.setattr(oref_map_render, "find_hebrew_font_path", lambda _p=None: None)
    png = render_oref_map_png(alert_cities=["קריית שמונה", "נהריה"], threat_category="uav_aircraft", auto_zoom=True)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5000


@pytest.mark.asyncio
async def test_callback_prefixes_route_oref_cmd_and_oref_prof(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "oref_cmd:" in CALLBACK_PREFIXES and "oref_prof:" in CALLBACK_PREFIXES
    calls: list[tuple[str, str]] = []

    async def fake_api_post(_m: str, _p: dict[str, Any]) -> bool:
        return True

    async def fake_cmd(_c: str, sub: str, **_kw: Any) -> dict[str, Any]:
        calls.append(("oref_cmd", sub))
        return {"ok": True}

    async def fake_prof(_c: str, sub: str, **_kw: Any) -> dict[str, Any]:
        calls.append(("oref_prof", sub))
        return {"ok": True}

    monkeypatch.setattr("services.notification_service.routers.telegram_callbacks.resolve_hook", lambda _n, _f: fake_api_post)
    monkeypatch.setattr("services.notification_service.services.oref_commands.handle_oref_command", fake_cmd)
    monkeypatch.setattr("services.notification_service.services.oref_profiles.handle_profile_command", fake_prof)
    await process_telegram_callback_query({"id": "q1", "data": "oref_cmd:status", "message": {"chat": {"id": "1"}}})
    await process_telegram_callback_query({"id": "q2", "data": "oref_prof:quiet:prof_1", "message": {"chat": {"id": "1"}}})
    assert calls == [("oref_cmd", "status"), ("oref_prof", "quiet prof_1 23:00-07:00")]

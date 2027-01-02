"""Tests for automatic & on-demand Pikud HaOref 3D simulated video alerts in Telegram."""

from __future__ import annotations

import html
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.notification_service.services.oref_commands import handle_oref_command
from services.notification_service.services.oref_event_handler import handle_oref_event
from services.notification_service.services.oref_video_alert import (
    SIM_VIDEO_DISCLAIMER,
    build_video_alert_caption,
    is_video_alert_eligible,
    reset_video_cooldown,
    send_telegram_oref_video,
)
from shared.events_topics_phase45_oref import TOPIC_OREF_ALERT_TRIGGERED


@pytest.fixture(autouse=True)
def _clear_cooldown() -> None:
    reset_video_cooldown()


def test_video_alert_eligibility_filters() -> None:
    assert is_video_alert_eligible({"threat_category": "rockets"}, enabled=True) is True
    assert is_video_alert_eligible({"threat_category": "uav_aircraft"}, enabled=True) is True
    assert is_video_alert_eligible({"threat_category": "rockets"}, enabled=False) is False
    assert is_video_alert_eligible({"threat_category": "rockets", "is_pre_alert": True}, enabled=True) is False
    assert is_video_alert_eligible({"threat_category": "rockets", "is_all_clear": True}, enabled=True) is False
    assert is_video_alert_eligible({"threat_category": "earthquake"}, enabled=True) is False


def test_video_caption_escapes_xss_and_includes_honest_disclaimer() -> None:
    cap = build_video_alert_caption(["<b>ראשון לציון</b>"], "ירי <script>alert(1)</script>", 90, wave_count=3)
    assert "<script>" not in cap
    assert "&lt;b&gt;ראשון לציון&lt;/b&gt;" in cap
    assert "גלים שאוחדו:</b> <code>3</code>" in cap
    assert html.escape(SIM_VIDEO_DISCLAIMER, quote=True) in cap


@pytest.mark.asyncio
async def test_send_video_respects_cooldown_and_force(tmp_path: Path) -> None:
    mp4 = tmp_path / "sim.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
    cfg = SimpleNamespace(telegram_bot_token="tok", oref_video_cooldown_seconds=120, oref_sim_video_path=str(mp4))
    post = AsyncMock(return_value=SimpleNamespace(raise_for_status=lambda: None))

    r1 = await send_telegram_oref_video("12345", cfg, cities=["תל אביב"], post_fn=post)
    r2 = await send_telegram_oref_video("12345", cfg, cities=["תל אביב"], post_fn=post)
    r3 = await send_telegram_oref_video("12345", cfg, cities=["תל אביב"], force=True, post_fn=post)
    assert r1["ok"] is True and r1["mode"] == "live"
    assert r2["mode"] == "suppressed_cooldown"
    assert r3["ok"] is True and r3["mode"] == "live"
    assert post.await_count == 2


@pytest.mark.asyncio
async def test_oref_event_handler_triggers_video_side_effect() -> None:
    cfg = SimpleNamespace(telegram_chat_id="999", oref_video_alerts_enabled=True, oref_webhook_enabled=False, oref_shelter_macro_enabled=False)
    video_fn = AsyncMock(return_value={"ok": True, "mode": "live"})
    event = {"event_id": "ev1", "payload": {"cat": "1", "threat_category": "rockets", "cities": ["ראשון לציון"], "migun_seconds": 90, "wave_count": 2}}
    res = await handle_oref_event(TOPIC_OREF_ALERT_TRIGGERED, event, settings_obj=cfg, video_fn=video_fn)
    assert res["video"]["ok"] is True
    assert video_fn.await_count == 1
    assert video_fn.await_args.kwargs["cities"] == ["ראשון לציון"]


@pytest.mark.asyncio
async def test_telegram_oref_video_command_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mp4 = tmp_path / "sim.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
    monkeypatch.setenv("OREF_SIM_VIDEO_PATH", str(mp4))
    res = await handle_oref_command("123", "video ראשון לציון", send_fn=AsyncMock())
    assert res["ok"] is True
    assert res["type"] == "oref_video"

"""Phase 17 Track 3 tests: Voice PWA Live Vision frame guard, bridge, triage tool, and PWA assets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from services.voice_agent.mcp_bridge import MCPTaskBridge
from services.voice_agent.vision_bridge import (
    MAX_FRAME_BYTES,
    VisionBridge,
    VisionFrameGuard,
    attach_video_track_handler,
    diagnose_shared_screen,
    select_diagnostic_agent,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
VOICE_PWA_DIR = REPO_ROOT / "web" / "voice-pwa"


@pytest.mark.asyncio
async def test_vision_frame_guard_rate_cap_size_cap_and_pii_redaction() -> None:
    received: list[tuple[Any, str]] = []

    async def sink(env: Any, frame_b64: str) -> None:
        received.append((env, frame_b64))

    guard = VisionFrameGuard(max_fps=1.0, max_bytes=MAX_FRAME_BYTES)
    bridge = VisionBridge(guard=guard, frame_sink=sink)
    small_jpeg = b"\xff\xd8\xff\xe0" + b"x" * 128

    ok1 = await bridge.ingest_frame(
        room_id="ops-voice-1",
        frame_bytes=small_jpeg,
        width=1280,
        height=720,
        mime_type="image/jpeg",
        timestamp_ms=1000,
        annotation_text="Error logged by admin@example.com api_key=sk-1234567890ab",
    )
    assert ok1["accepted"] is True
    assert ok1["envelope"].redacted is True
    assert len(received) == 1

    # Too soon (<1000ms -> violates 1 fps cap)
    rate_drop = await bridge.ingest_frame(
        room_id="ops-voice-1",
        frame_bytes=small_jpeg,
        width=1280,
        height=720,
        timestamp_ms=1500,
    )
    assert rate_drop == {"accepted": False, "reason": "rate_limited"}

    # Oversized frame (>512KB) rejected
    big_drop = await bridge.ingest_frame(
        room_id="ops-voice-1",
        frame_bytes=b"0" * (MAX_FRAME_BYTES + 1),
        width=1280,
        height=720,
        timestamp_ms=3000,
    )
    assert big_drop == {"accepted": False, "reason": "frame_too_large"}

    # Unsupported MIME rejected
    mime_drop = await bridge.ingest_frame(
        room_id="ops-voice-1",
        frame_bytes=small_jpeg,
        width=640,
        height=480,
        mime_type="video/mp4",
        timestamp_ms=4000,
    )
    assert mime_drop == {"accepted": False, "reason": "unsupported_mime"}

    # Next frame after >=1000ms accepted cleanly
    ok2 = await bridge.ingest_frame(
        room_id="ops-voice-1",
        frame_bytes=small_jpeg,
        width=640,
        height=480,
        source="camera",
        timestamp_ms=2500,
    )
    assert ok2["accepted"] is True and ok2["envelope"].source == "camera"
    assert bridge.accepted_count == 2 and bridge.dropped_count == 3


@pytest.mark.asyncio
async def test_diagnose_shared_screen_routes_sre_vs_qa_and_enforces_confirmation() -> None:
    assert select_diagnostic_agent("רואים 502 Bad Gateway ב-api-gateway", "api-gateway") == "IncidentSREAgent"
    assert select_diagnostic_agent("הכפתור במסך לא מגיב בבדיקת UI", "control-plane") == "QAPlaywrightAndE2EAgent"

    captured_prompts: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.read().decode("utf-8"))
        captured_prompts.append(body["prompt"])
        return httpx.Response(200, json={"result": {"response": "בוצע אבחון Read-Only."}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        bridge = MCPTaskBridge(base_url="http://mcp-gw.local:8000", client=client)

        sre_res = await diagnose_shared_screen(
            "שגיאת timeout בשירות api-gateway עם token=secret12345",
            "api-gateway",
            bridge=bridge,
            telegram_chat_id=1001,
        )
        assert sre_res["ok"] is True
        assert sre_res["target_agent"] == "IncidentSREAgent"
        assert sre_res["read_only"] is True
        assert sre_res["redacted"] is True
        assert "secret12345" not in captured_prompts[-1]

        blocked = await diagnose_shared_screen(
            "בצע rollout restart",
            "api-gateway",
            is_mutating=True,
            confirmed=False,
            bridge=bridge,
        )
        assert blocked["ok"] is False and blocked["requires_confirmation"] is True
        assert len(captured_prompts) == 1

        allowed = await diagnose_shared_screen(
            "הכפתור בטופס לא עובד בדפדפן",
            "voice-pwa",
            is_mutating=True,
            confirmed=True,
            bridge=bridge,
        )
        assert allowed["ok"] is True and allowed["target_agent"] == "QAPlaywrightAndE2EAgent"
        assert len(captured_prompts) == 2


def test_attach_video_track_handler_and_voice_pwa_opt_in_assets() -> None:
    handlers: dict[str, Any] = {}

    class DummyRoom:
        name = "ops-voice-test"

        def on(self, event: str, cb: Any) -> None:
            handlers[event] = cb

    vbridge = attach_video_track_handler(DummyRoom(), max_fps=1.0, max_bytes=MAX_FRAME_BYTES)
    assert "track_subscribed" in handlers and vbridge.guard.max_fps == 1.0

    html = (VOICE_PWA_DIR / "index.html").read_text(encoding="utf-8")
    css = (VOICE_PWA_DIR / "styles.css").read_text(encoding="utf-8")
    js = (VOICE_PWA_DIR / "app.js").read_text(encoding="utf-8")
    assert "שתף מסך / מצלמה" in html
    assert "shareVisionBtn" in html and "liveVisionBadge" in html
    assert ".live-vision-badge" in css and "pulse-live" in css
    assert "getDisplayMedia" in js and "getUserMedia" in js
    assert "MAX_VISION_BYTES" in js and "VISION_INTERVAL_MS" in js

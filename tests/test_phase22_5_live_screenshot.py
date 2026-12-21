"""Offline tests for Phase 22.5 — live screenshot capture & Telegram sendPhoto."""

from __future__ import annotations

import base64
import io
import json
import time
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageGrab

from services.local_pc_bridge import gui_executors as gx
from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.main import (
    HMAC_SIGNATURE_HEADER,
    HMAC_TIMESTAMP_HEADER,
    create_app,
)
from services.local_pc_bridge.security_guard import KillSwitchState, compute_bridge_hmac
from services.notification_service.services import pc_gui_commands as pcmd
from services.notification_service.services import telegram_client as tg_client
from shared import schemas_phase22 as s22

SECRET = "phase22-5-test-secret"


def _hdrs(body: bytes) -> dict[str, str]:
    ts = str(int(time.time()))
    return {"Content-Type": "application/json", HMAC_TIMESTAMP_HEADER: ts, HMAC_SIGNATURE_HEADER: compute_bridge_hmac(SECRET, ts, body)}


def _cfg(*, offline_mock: bool = False) -> PCBridgeSettings:
    return PCBridgeSettings(
        _env_file=None, pc_bridge_host="127.0.0.1", pc_bridge_port=8787,
        pc_bridge_secret=SECRET, pc_gui_offline_mock=offline_mock,
    )


def _patch_fake_grab(monkeypatch: pytest.MonkeyPatch, img: Image.Image, calls: list[int]) -> None:
    def _fake_grab(*_a: Any, **_kw: Any) -> Image.Image:
        calls.append(1)
        return img

    monkeypatch.setattr(ImageGrab, "grab", _fake_grab)


def test_live_capture_returns_bounded_jpeg_base64(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    _patch_fake_grab(monkeypatch, Image.new("RGBA", (1920, 1080), (40, 120, 200, 255)), calls)
    monkeypatch.setattr(gx, "_get_active_window_title", lambda: "notes.txt - Notepad")

    res = gx.capture_screen(s22.PCScreenCaptureRequest(window_title="Notepad", max_width=1920, max_height=1080, dry_run=False), _cfg())
    assert calls == [1]
    assert res.status == "ok" and res.mode == "live"
    assert res.width <= 1280 and res.height <= 720
    assert res.image_base64 is not None
    raw = base64.b64decode(res.image_base64)
    assert raw.startswith(b"\xff\xd8") and len(raw) <= gx.MAX_SCREENSHOT_BYTES
    with Image.open(io.BytesIO(raw)) as decoded:
        assert decoded.size == (res.width, res.height)


def test_live_capture_blocks_hard_deny_before_grab(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    _patch_fake_grab(monkeypatch, Image.new("RGB", (640, 480), (0, 0, 0)), calls)
    monkeypatch.setattr(gx, "_get_active_window_title", lambda: "Visual Studio Code")

    for denied in ("Bank Leumi Online", "1Password Vault", "regedit", "User Account Control"):
        with pytest.raises(PermissionError):
            gx.capture_screen(s22.PCScreenCaptureRequest(window_title=denied, dry_run=False), _cfg())
    assert calls == []

    monkeypatch.setattr(gx, "_get_active_window_title", lambda: "בנק הפועלים - חשבון עו\"ש")
    with pytest.raises(PermissionError, match="hard_deny"):
        gx.capture_screen(s22.PCScreenCaptureRequest(window_title=None, dry_run=False), _cfg())
    client = TestClient(create_app(settings=_cfg(), kill_switch=KillSwitchState()))
    body = json.dumps({"dry_run": False}).encode()
    assert client.post("/pc/gui/screen", content=body, headers=_hdrs(body)).status_code == 403
    assert calls == []


def test_dry_run_and_offline_mock_never_grab_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    _patch_fake_grab(monkeypatch, Image.new("RGB", (640, 480), (10, 20, 30)), calls)
    monkeypatch.setattr(gx, "_get_active_window_title", lambda: "Notepad")

    r1 = gx.capture_screen(s22.PCScreenCaptureRequest(window_title="Notepad", dry_run=True), _cfg(offline_mock=False))
    r2 = gx.capture_screen(s22.PCScreenCaptureRequest(window_title="Notepad", dry_run=False), _cfg(offline_mock=True))
    assert calls == []
    assert r1.mode == "dry_run" and r1.status == "dry_run" and r1.image_base64 is None
    assert r2.mode == "dry_run" and r2.status == "ok" and r2.image_base64 is None


@pytest.mark.asyncio
async def test_telegram_pc_screen_live_send_photo_and_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), (20, 80, 160)).save(buf, format="JPEG")
    sample_jpeg = buf.getvalue()
    sample_b64 = base64.b64encode(sample_jpeg).decode("ascii")

    sent_texts: list[str] = []
    sent_photos: list[tuple[str, bytes, str]] = []
    captured_reqs: list[tuple[str, str, dict[str, Any] | None]] = []

    async def _send_text(cid: str, text: str) -> None:
        sent_texts.append(text)

    async def _send_photo(cid: str, data: bytes, caption: str) -> bool:
        sent_photos.append((cid, data, caption))
        return True

    async def _fake_bridge(method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        captured_reqs.append((method, path, payload))
        if payload and payload.get("dry_run") is False:
            return {"status": "ok", "mode": "live", "window_title": "Notepad", "width": 320, "height": 180, "image_base64": sample_b64, "pii_redacted": True, "masked_entities": ["EMAIL"]}
        return {"status": "dry_run", "mode": "dry_run", "window_title": "Notepad", "width": 320, "height": 180, "image_base64": None, "pii_redacted": True, "masked_entities": []}

    monkeypatch.setattr(pcmd, "_live_gui_request", _fake_bridge)
    monkeypatch.setenv("PC_GUI_OFFLINE_MOCK", "false")
    res_live = await pcmd.handle_pc_screen("42", "Notepad", user_role="developer", user_id=None, send_fn=_send_text, send_photo_fn=_send_photo)
    assert res_live["ok"] is True and res_live["mode"] == "live" and res_live["photo_sent"] is True
    assert captured_reqs[0] == ("POST", "/pc/gui/screen", {**captured_reqs[0][2], "dry_run": False})
    assert len(sent_photos) == 1 and sent_photos[0][1] == sample_jpeg
    assert "Notepad" in sent_photos[0][2] and "320x180" in sent_photos[0][2] and "מיסוך PII" in sent_photos[0][2]
    assert sent_texts == []

    monkeypatch.setenv("PC_GUI_OFFLINE_MOCK", "true")
    res_dry = await pcmd.handle_pc_screen("42", "Notepad", user_role="admin", user_id=None, send_fn=_send_text, send_photo_fn=_send_photo)
    assert res_dry["ok"] is True and res_dry["mode"] == "dry_run"
    assert len(sent_photos) == 1 and len(sent_texts) == 1

    # RBAC 403 & Kill Switch 503
    res_rbac = await pcmd.handle_pc_screen("42", "Notepad", user_role="viewer", user_id=None, send_fn=_send_text, send_photo_fn=_send_photo)
    assert res_rbac["status_code"] == 403

    async def _killed(*_a: Any, **_kw: Any) -> Any:
        req = httpx.Request("POST", "http://127.0.0.1:8787/pc/gui/screen")
        raise httpx.HTTPStatusError("killed", request=req, response=httpx.Response(503, request=req))

    monkeypatch.setattr(pcmd, "_live_gui_request", _killed)
    monkeypatch.setenv("PC_GUI_OFFLINE_MOCK", "false")
    res_503 = await pcmd.handle_pc_screen("42", "Notepad", user_role="developer", user_id=None, send_fn=_send_text, send_photo_fn=_send_photo)
    assert res_503["ok"] is False and res_503["status_code"] == 503


@pytest.mark.asyncio
async def test_telegram_send_photo_multipart(monkeypatch: pytest.MonkeyPatch) -> None:
    posts: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    class _FakeClient:
        def __init__(self, **_kw: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

        async def post(self, url: str, *, data: dict[str, Any], files: dict[str, Any]) -> httpx.Response:
            posts.append((url, data, files))
            return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(tg_client.settings, "telegram_bot_token", "fake-token")
    monkeypatch.setattr(tg_client.httpx, "AsyncClient", _FakeClient)
    assert await tg_client._telegram_send_photo("99", b"\xff\xd8JPEGDATA", "📸 **חלון** `Notepad`") is True
    assert posts[0][0].endswith("/sendPhoto")
    assert posts[0][1]["chat_id"] == "99" and posts[0][1]["parse_mode"] == "HTML"
    assert posts[0][2]["photo"] == ("screen.jpg", b"\xff\xd8JPEGDATA", "image/jpeg")
    assert await tg_client._telegram_send_photo("99", b"\x89PNGDATA", "") is True
    assert posts[1][2]["photo"][0] == "screen.png" and posts[1][2]["photo"][2] == "image/png"
    assert await tg_client._telegram_send_photo("99", b"", "x") is False

"""Offline Zero-Trust tests for Phase 22 (local_pc_bridge Layer 2 GUI, MCP, HITL CRITICAL & /pc)."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.hitl_service import handlers_phase22 as h22
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import RiskLevel, policy_engine
from services.local_pc_bridge import gui_executors as gx
from services.local_pc_bridge import gui_guard as gg
from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.main import (
    HMAC_SIGNATURE_HEADER,
    HMAC_TIMESTAMP_HEADER,
    create_app,
)
from services.local_pc_bridge.security_guard import KillSwitchState, compute_bridge_hmac
from services.mcp_server_service import tools_pc_bridge_gui as gtools
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.notification_service.services import pc_gui_commands as pcmd
from shared import events_topics as et
from shared import schemas_phase22 as s22
from shared.rbac import check_mcp_tool_permission, check_tool_rbac

SECRET = "phase22-test-bridge-secret"


def _hdrs(body: bytes, *, secret: str = SECRET) -> dict[str, str]:
    ts = str(int(time.time()))
    return {"Content-Type": "application/json", HMAC_TIMESTAMP_HEADER: ts, HMAC_SIGNATURE_HEADER: compute_bridge_hmac(secret, ts, body)}


def _cfg(**kw: Any) -> PCBridgeSettings:
    return PCBridgeSettings(_env_file=None, pc_bridge_host="127.0.0.1", pc_bridge_port=8787, pc_bridge_secret=SECRET, pc_gui_offline_mock=True, **kw)


def test_topics_schemas_and_loopback_bind() -> None:
    for topic in (et.TOPIC_PC_GUI_REQUESTED, et.TOPIC_PC_GUI_EXECUTED, et.TOPIC_PC_SCREEN_CAPTURED):
        assert topic in et.ALL_TOPICS
    for bad_host in ("0.0.0.0", "192.168.1.10"):
        with pytest.raises(ValueError, match="127.0.0.1"):
            PCBridgeSettings(_env_file=None, pc_bridge_host=bad_host, pc_bridge_secret=SECRET)
    assert s22.PCGuiActionRequest(action_type="focus_window", window_title="Notepad").dry_run is True


def test_hard_deny_unbypassable_pii_redaction_and_bounds() -> None:
    evil_allow = ("1password", "bitwarden", "keepass", "bank", "בנק", "לאומי", "הפועלים", "uac", "regedit", "vscode")
    for title in (
        "Bank Leumi Online", "בנק הפועלים - חשבון", "דיסקונט", "מזרחי",
        "1Password Vault", "Bitwarden Desktop", "KeePassXC",
        "User Account Control - consent.exe", "Registry Editor (regedit)", "mmc.exe", "lsass.exe",
    ):
        ok, reason = gg.validate_gui_window(title, evil_allow)
        assert not ok and reason.startswith("hard_deny:"), f"Expected hard_deny for {title}"
    assert gg.validate_gui_window("Unknown App", ("vscode",)) == (False, "not_in_gui_allowlist")
    assert gg.validate_gui_window("Visual Studio Code", ("visual studio code",)) == (True, "ok")

    raw = "key=sk-123456789012345678901234 id=123-45-6789 phone=050-1234567 mail=a@b.com password=abc"
    masked, ents = gg.redact_screen_pii(raw)
    assert "sk-12345" not in masked and "050-1234567" not in masked and "a@b.com" not in masked and "abc" not in masked
    assert {"API_KEY", "SSN_OR_ID", "IL_PHONE", "EMAIL", "SECRET_ASSIGNMENT"}.issubset(set(ents))
    w, h = gg.bound_resolution(3840, 2160, max_width=1280, max_height=720)
    assert w <= 1280 and h <= 720


def test_gui_executors_dry_run_and_validation() -> None:
    cfg = _cfg()
    wins = gx.list_windows(cfg.parsed_allowed_gui_windows(), windows=[
        {"window_id": "1", "title": "Notepad - 050-1234567", "process_name": "notepad.exe"},
        {"window_id": "2", "title": "1Password", "process_name": "1Password.exe"},
    ])
    assert wins[0].allowed and "050-1234567" not in wins[0].title
    assert not wins[1].allowed and str(wins[1].blocked_reason).startswith("hard_deny:")

    scr = gx.capture_screen(s22.PCScreenCaptureRequest(window_title="Notepad", max_width=1920, max_height=1080), cfg, mock_text="email a@b.com")
    assert scr.status == "dry_run" and scr.mode == "dry_run" and scr.image_base64 is None and scr.width <= 1280 and "a@b.com" not in scr.extracted_text
    with pytest.raises(PermissionError):
        gx.capture_screen(s22.PCScreenCaptureRequest(window_title="1Password"), cfg)

    assert gx.focus_window("Notepad", cfg).status == "dry_run"
    assert gx.gui_click("Notepad", 10, 20, cfg).status == "dry_run"
    typed = gx.gui_type_text("Notepad", "secret=topsecret", cfg)
    assert typed.status == "dry_run" and "topsecret" not in typed.dry_run_preview
    with pytest.raises(ValueError):
        gx.execute_gui_action(s22.PCGuiActionRequest(action_type="gui_click", window_title="Notepad"), cfg)
    with pytest.raises(ValueError):
        gx.execute_gui_action(s22.PCGuiActionRequest(action_type="gui_type_text", window_title="Notepad", text=""), cfg)
    with pytest.raises(PermissionError):
        gx.focus_window("Bank Leumi", cfg)


def test_bridge_http_gui_hmac_and_kill_switch_503() -> None:
    ks = KillSwitchState()
    client = TestClient(create_app(settings=_cfg(), kill_switch=ks))
    assert client.get("/pc/gui/windows").status_code == 401
    assert client.get("/pc/gui/windows", headers=_hdrs(b"", secret="wrong")).status_code == 401
    assert client.get("/pc/gui/windows", headers=_hdrs(b"")).status_code == 200

    scr_body = json.dumps({"window_title": "Notepad", "dry_run": True}).encode()
    assert client.post("/pc/gui/screen", content=scr_body, headers=_hdrs(scr_body)).status_code == 200
    bad_scr = json.dumps({"window_title": "1Password"}).encode()
    assert client.post("/pc/gui/screen", content=bad_scr, headers=_hdrs(bad_scr)).status_code == 403

    act_body = json.dumps({"action_type": "gui_click", "window_title": "Notepad", "x": 10, "y": 20}).encode()
    assert client.post("/pc/gui/action", content=act_body, headers=_hdrs(act_body)).json()["status"] == "dry_run"
    bad_act = json.dumps({"action_type": "gui_click", "window_title": "Notepad"}).encode()
    assert client.post("/pc/gui/action", content=bad_act, headers=_hdrs(bad_act)).status_code == 400
    deny_act = json.dumps({"action_type": "focus_window", "window_title": "regedit"}).encode()
    assert client.post("/pc/gui/action", content=deny_act, headers=_hdrs(deny_act)).status_code == 403

    kill_body = json.dumps({"reason": "stop"}).encode()
    assert client.post("/pc/kill", content=kill_body, headers=_hdrs(kill_body)).status_code == 200
    assert client.get("/health").status_code == 200 and client.get("/health").json()["killed"] is True
    assert client.get("/pc/gui/windows", headers=_hdrs(b"")).status_code == 503
    assert client.post("/pc/gui/screen", content=scr_body, headers=_hdrs(scr_body)).status_code == 503
    assert client.post("/pc/gui/action", content=act_body, headers=_hdrs(act_body)).status_code == 503


@pytest.mark.asyncio
async def test_mcp_45_tools_rbac_hitl_critical_ledger_and_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(TOOL_REGISTRY) == 83
    assert check_tool_role_permission("viewer", "pc_list_windows") and check_mcp_tool_permission("viewer", "pc_list_windows")
    assert not check_tool_role_permission("viewer", "pc_capture_screen") and check_tool_role_permission("developer", "pc_capture_screen")
    assert not check_tool_role_permission("developer", "pc_gui_action") and check_tool_role_permission("admin", "pc_gui_action")
    ok, reason = check_tool_rbac("admin", "pc_gui_action", trigger_source="webhook", hitl_approved=False)
    assert not ok and "webhook_requires_hitl" in reason

    mc = gtools.InMemoryPCBridgeGuiClient(cfg=_cfg())
    assert (await gtools.pc_list_windows(client=mc))["count"] >= 1
    assert (await gtools.pc_capture_screen(window_title="Notepad", client=mc))["status"] == "dry_run"
    with pytest.raises(PermissionError):
        await gtools.pc_gui_action("focus_window", "Notepad", caller_role="developer", client=mc)
    with pytest.raises(PermissionError):
        await gtools.pc_gui_action("focus_window", "1Password", caller_role="admin", client=mc)
    assert (await gtools.pc_gui_action("focus_window", "Notepad", caller_role="admin", client=mc))["requires_hitl"] is True
    mc.killed = True
    with pytest.raises(RuntimeError, match="Kill Switch"):
        await gtools.pc_list_windows(client=mc)

    monkeypatch.setattr("services.hitl_service.handlers_phase22._call_live_gui_bridge", lambda *a, **kw: None)
    policy_engine.reload()
    ev = policy_engine.evaluate("pc_gui_action", auto_approve=True)
    assert ev.risk_level is RiskLevel.CRITICAL and ev.ttl_seconds == 600 and not ev.auto_approve_allowed
    assert "pc_gui_action" in WRITE_HANDLERS
    prev = build_dry_run_preview("pc_gui_action", {"action_type": "gui_type_text", "window_title": "Notepad", "text": "password=x"})
    assert prev["kind"] == "phase22_pc_gui" and prev["ledger_sign_required"] and "x" not in prev["masked_text"]
    with pytest.raises(HTTPException) as e1:
        h22.execute_pc_gui_action({"action_type": "focus_window", "window_title": "Notepad", "role": "developer", "dry_run_preview": "p"})
    assert e1.value.status_code == 403
    with pytest.raises(HTTPException) as e2:
        h22.execute_pc_gui_action({"action_type": "focus_window", "window_title": "Notepad", "role": "admin"})
    assert e2.value.status_code == 400
    with pytest.raises(HTTPException) as e3:
        h22.execute_pc_gui_action({"action_type": "focus_window", "window_title": "1Password", "role": "admin", "dry_run_preview": "p"})
    assert e3.value.status_code == 403
    res = h22.execute_pc_gui_action({"action_type": "focus_window", "window_title": "Notepad", "role": "admin", "dry_run_preview": prev["summary_line"]})
    assert res["risk_level"] == "CRITICAL" and res["ledger_signature"] and h22.get_phase22_ledger_signer().verify_chain("default")["valid"]

    async def _no_live(*_a: Any, **_kw: Any) -> None:
        return None

    sent: list[str] = []

    async def _send(cid: str, text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(pcmd, "_live_gui_request", _no_live)
    assert (await pcmd.handle_pc_windows("1", send_fn=_send))["ok"] is True
    assert (await pcmd.handle_pc_screen("1", "Notepad", user_role="viewer", user_id=None, send_fn=_send))["status_code"] == 403
    assert (await pcmd.handle_pc_screen("1", "1Password", user_role="developer", user_id=None, send_fn=_send))["status_code"] == 403
    assert (await pcmd.handle_pc_screen("1", "Notepad", user_role="developer", user_id=None, send_fn=_send))["ok"] is True and sent

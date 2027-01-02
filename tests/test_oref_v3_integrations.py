"""Integration tests for Phase 47 PC overlay, HA scenes, HITL meeting guard, and MCP #90 v3."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from services.hitl_service.handlers import build_dry_run_preview
from services.hitl_service.handlers_phase47_oref import execute_oref_notify_meeting_pause
from services.local_pc_bridge.shelter_router import DEFAULT_SHELTER_STATE
from services.local_pc_bridge.shelter_router import router as shelter_router
from services.mcp_server_service.tools_oref_alerts import InMemoryOrefAlertsClient, oref_alerts_ops
from services.notification_service.services.oref_ha_webhook import (
    build_ha_webhook_payload,
    dispatch_oref_ha_webhook,
)
from services.notification_service.services.oref_meeting_guard import build_meeting_pause_proposal
from shared.schemas_phase47_oref import MeetingPauseProposalRequest


def test_pc_shelter_overlay_and_restore_mock_safe() -> None:
    DEFAULT_SHELTER_STATE.reset()
    app = FastAPI()
    app.include_router(shelter_router)
    tc = TestClient(app)

    act = tc.post("/pc/shelter/activate", json={"dry_run": False, "overlay_countdown": True, "cities": ["תל אביב"]})
    assert act.status_code == 200
    body = act.json()
    assert body["activated"] is True
    assert body["actions"]["overlay_countdown"]["mode"] == "mock"

    rst = tc.post("/pc/shelter/restore", json={"dry_run": False})
    assert rst.status_code == 200
    rbody = rst.json()
    assert rbody["restored"] is True
    assert rbody["actions"]["close_overlay"]["mode"] == "mock"
    assert rbody["actions"]["unmute_media"]["mode"] == "mock"
    assert tc.get("/pc/shelter/status").json()["activated"] is False


def test_home_assistant_scene_hints_and_ssrf_guard() -> None:
    p_pre = build_ha_webhook_payload("oref.alert.triggered", {"threat_category": "pre_alert", "cities": ["אשדוד"]})
    assert p_pre["scene_hint"] == "pre_alert_amber" and p_pre["previous_scene_restore"] is False

    p_r = build_ha_webhook_payload("oref.alert.triggered", {"threat_category": "rockets", "cities": ["שדרות"]})
    assert p_r["scene_hint"] == "critical_shelter_red" and "corridor_lights_on" in p_r["recommended_actions"]

    p_clr = build_ha_webhook_payload("oref.alert.cleared", {"threat_category": "all_clear", "cities": ["שדרות"]})
    assert p_clr["scene_hint"] == "all_clear_green" and p_clr["previous_scene_restore"] is True

    denied = asyncio.run(
        dispatch_oref_ha_webhook(
            "oref.alert.triggered",
            {"threat_category": "rockets"},
            enabled=True,
            url="http://169.254.169.254/hook",
            allowlist="ha.example.com",
            token="TOP_SECRET_123",
        )
    )
    assert denied["ok"] is False and denied["status_code"] == 403 and "TOP_SECRET_123" not in str(denied)


def test_meeting_guard_hitl_handler_and_preview() -> None:
    prop = build_meeting_pause_proposal(
        MeetingPauseProposalRequest(meeting_title="Weekly Sync", threat_category="rockets", cities=["תל אביב"], attendees_count=5),
        tenant_id="tenant-1",
    )
    assert prop["hitl_action_type"] == "oref_notify_meeting_pause" and prop["executed_write"] is False

    preview = build_dry_run_preview("oref_notify_meeting_pause", prop["dry_run_preview"])
    assert preview["risk_level"] == "MEDIUM" and preview["allow_auto_approve"] is False

    with pytest.raises(HTTPException) as exc_v:
        execute_oref_notify_meeting_pause({**prop["dry_run_preview"], "caller_role": "viewer", "status": "approved"})
    assert exc_v.value.status_code == 403

    with pytest.raises(HTTPException) as exc_p:
        execute_oref_notify_meeting_pause({**prop["dry_run_preview"], "caller_role": "operator", "status": "pending"})
    assert exc_p.value.status_code == 403

    res = execute_oref_notify_meeting_pause({**prop["dry_run_preview"], "caller_role": "operator", "status": "approved"})
    assert res["ok"] is True and res["executed_write"] is True and res["audit_receipt_id"]


def test_mcp_tool_90_v3_read_only_actions() -> None:
    backend = InMemoryOrefAlertsClient()
    for act, city in (("playbooks", "earthquake"), ("corridor", "תל אביב,ירושלים"), ("checkin_status", "chk_1")):
        out = oref_alerts_ops(action=act, city=city, caller_role="viewer", client=backend)
        assert out["ok"] is True and out["read_only"] is True and out["executed_write"] is False
        assert "<untrusted_data" in out["untrusted_data"] and out["safety_disclaimer"]

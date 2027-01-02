"""Offline deterministic tests for Phase 45 (HITL, MCP, PC bridge, briefing, macro, HA webhook, shelters, SSE)."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from services.api_gateway.command_center_oref import diff_oref_sse_events
from services.api_gateway.command_center_sse import build_safe_snapshot
from services.hitl_service import handlers_phase45_oref as hitl_oref
from services.israel_lifeops_service import shelters_il
from services.israel_lifeops_service.config import IsraelLifeOpsSettings
from services.israel_lifeops_service.shelters_router import create_shelters_router
from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.focus_guard_router import FocusSessionManager
from services.local_pc_bridge.main import create_app as create_pc_app
from services.local_pc_bridge.security_guard import compute_bridge_hmac
from services.mcp_server_service.tools_oref_alerts import InMemoryOrefAlertsClient, oref_alerts_ops
from services.notification_service.services import (
    oref_briefing_provider as briefing_oref,
)
from services.notification_service.services import (
    oref_ha_webhook as ha_wh,
)
from services.notification_service.services import (
    oref_shelter_macro as shelter_macro,
)
from services.notification_service.services.briefing_v2_aggregator import build_proactive_briefing
from shared import schemas_phase45_oref as s45
from shared.schemas_pc_focus import FocusSessionRequest


def test_hitl_v2_oref_handlers_approved_idempotent_and_rejected() -> None:
    hitl_oref.reset_phase45_oref_state()
    calls: list[tuple[str, str]] = []

    def _oref_api(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        return httpx.Response(200, json={"subscriptions": ["תל אביב - מרכז העיר"] if req.method == "POST" else ["*"]})

    tr = httpx.MockTransport(_oref_api)
    base = {"city": "תל אביב - מרכז העיר", "profile_name": "בית", "chat_id": "99887766", "tenant_id": "t-1", "caller_role": "admin"}
    for bad in ({"approved": False}, {"status": "rejected"}, {"expires_at": (datetime.now(UTC) - timedelta(seconds=5)).isoformat()}):
        with pytest.raises(HTTPException) as exc:
            hitl_oref.execute_oref_subscribe_city({**base, **bad}, transport=tr)
        assert exc.value.status_code == 403 and exc.value.detail["error_code"] == s45.OREF_HITL_REJECTED  # type: ignore[index]
        assert exc.value.detail["executed_write"] is False  # type: ignore[index]
    assert calls == []
    r1 = hitl_oref.execute_oref_subscribe_city({**base, "approved": True, "approved_by": "ops-admin", "idempotency_key": "k1"}, transport=tr)
    assert r1["ok"] is True and r1["executed_write"] is True and r1["audit_receipt_id"] and r1["chat_id_masked"] == "****7766"
    assert hitl_oref.execute_oref_subscribe_city({**base, "approved": True, "approved_by": "ops-admin", "idempotency_key": "k1"}, transport=tr)["idempotent_replay"] is True
    assert len(calls) == 1
    ru = hitl_oref.execute_oref_unsubscribe_city({**base, "approved": True, "approved_by": "ops-admin"}, transport=tr)
    assert ru["ok"] is True and ru["executed_write"] is True and calls[-1][0] == "DELETE"
    hitl_oref.reset_phase45_oref_state()


def test_mcp_tool_90_v2_stats_and_profiles_mask_chat_id() -> None:
    class _V2Backend(InMemoryOrefAlertsClient):
        def get_stats(self, days: int = 7, include_drills: bool = False) -> dict[str, Any]:
            return {"mode": "offline_fallback", "window_days": days, "total_alerts": 4, "top_cities": [{"city": "אשדוד", "count": 4}]}

        def list_profiles(self, tenant_id: str | None = None, chat_id: str | None = None) -> dict[str, Any]:
            return {"mode": "offline_fallback", "profiles": [{"profile_id": "p1", "chat_id": "123456789", "name": "בית"}]}

    backend = _V2Backend()
    st = oref_alerts_ops(action="stats", days=7, caller_role="viewer", client=backend)
    assert st["ok"] is True and st["read_only"] is True and st["stats"]["total_alerts"] == 4
    pr = oref_alerts_ops(action="profiles", caller_role="viewer", client=backend)
    assert pr["ok"] is True and pr["profiles"][0]["chat_id_masked"] == "****6789" and "123456789" not in json.dumps(pr)


def test_pc_bridge_shelter_hmac_dry_run_and_focus_pause_resume() -> None:
    secret = "test-bridge-secret-phase45"
    app = create_pc_app(settings=PCBridgeSettings(pc_bridge_secret=secret))
    body = json.dumps({"cities": ["תל אביב"], "is_drill": True}).encode("utf-8")
    ts = str(int(time.time()))
    sig = compute_bridge_hmac(secret, ts, body)
    with TestClient(app) as client:
        assert client.post("/pc/shelter/activate", content=body, headers={"Content-Type": "application/json"}).status_code == 401
        r = client.post("/pc/shelter/activate", content=body, headers={"Content-Type": "application/json", "X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": sig})
        assert r.status_code == 200 and r.json()["dry_run"] is True and r.json()["safety_disclaimer"] == s45.SAFETY_DISCLAIMER
        assert r.json()["actions"]["mute_media"]["dry_run"] is True
    mgr = FocusSessionManager()
    mgr.start(FocusSessionRequest(duration_minutes=25, role="admin", dry_run=True))
    assert mgr.pause(reason="shelter_routine")["paused"] is True
    mgr.record_muted()
    assert mgr.status().muted_count == 0 and mgr.resume()["paused"] is False and mgr.status().active is True
    mgr.record_muted()
    assert mgr.status().muted_count == 1


@pytest.mark.asyncio
async def test_briefing_oref_summary_and_unavailable_fallback() -> None:
    ok_tr = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"poller_state": "running"}) if "status" in req.url.path else httpx.Response(200, json={"alerts": [{"cities": ["ראשון לציון"], "alert_date": datetime.now(UTC).isoformat()}]})
    )
    ok_sum = await briefing_oref.fetch_oref_briefing_summary(city="ראשון לציון", transport=ok_tr)
    assert ok_sum["status"] == "ok" and ok_sum["overnight_count"] == 1 and ok_sum["route_alert_count"] == 1
    fail_sum = await briefing_oref.fetch_oref_briefing_summary(city="ראשון לציון", transport=httpx.MockTransport(lambda _r: httpx.Response(503)))
    assert fail_sum["status"] == "unavailable" and fail_sum["safety_disclaimer"] == s45.SAFETY_DISCLAIMER

    async def _unavail() -> dict[str, Any]:
        return fail_sum

    report = await build_proactive_briefing(mode="morning", city="ראשון לציון", providers={"oref_summary": _unavail})
    assert report.ok is True and any(s.source == "oref_summary" for s in report.sections)


@pytest.mark.asyncio
async def test_shelter_macro_opt_in_gate() -> None:
    assert shelter_macro.is_shelter_macro_eligible({"threat_category": "pre_alert", "severity": "warning"}, enabled=True) is False
    assert shelter_macro.is_shelter_macro_eligible({"threat_category": "rockets", "severity": "critical"}, enabled=False) is False
    assert shelter_macro.is_shelter_macro_eligible({"threat_category": "rockets", "severity": "critical"}, enabled=True) is True
    skipped = await shelter_macro.execute_shelter_routine(enabled=False, bridge_url="http://127.0.0.1:8016", bridge_secret="s")
    assert skipped["skipped"] is True and skipped["actions"]["mute_media"] == "skipped"


@pytest.mark.asyncio
async def test_ha_webhook_ssrf_failure_and_zero_token_leak(caplog: pytest.LogCaptureFixture) -> None:
    ha_wh.reset_oref_webhook_metrics()
    secret_tok = "SUPER_SECRET_HA_TOKEN_DO_NOT_LOG"
    caplog.set_level(logging.WARNING)
    for bad_url, ips in (
        ("http://ha.example.com/hook", ["93.184.216.34"]), ("https://evil.example.com/hook", ["93.184.216.34"]),
        ("https://ha.example.com/hook", ["127.0.0.1"]), ("https://ha.example.com/hook", ["169.254.169.254"]),
        ("https://ha.example.com/hook", ["::1"]),
    ):
        r = await ha_wh.dispatch_oref_ha_webhook(
            "oref.alert.triggered", {"threat_category": "rockets", "cities": ["תל אביב"]},
            enabled=True, url=bad_url, allowlist="ha.example.com", token=secret_tok, resolver=lambda _h, ips=ips: ips,
        )
        assert r["ok"] is False and r["status_code"] == 403 and r["error_code"] == s45.OREF_WEBHOOK_DENIED
    assert ha_wh.get_oref_webhook_metrics()["oref_webhook_denied_total"] == 5
    r_502 = await ha_wh.dispatch_oref_ha_webhook(
        "oref.alert.triggered", {"threat_category": "rockets", "cities": ["תל אביב"]},
        enabled=True, url="https://ha.example.com/hook", allowlist="ha.example.com", token=secret_tok,
        resolver=lambda _h: ["93.184.216.34"], transport=httpx.MockTransport(lambda _req: httpx.Response(500)),
    )
    assert r_502["ok"] is False and r_502["status_code"] == 502 and r_502["error_code"] == s45.OREF_WEBHOOK_FAILED
    assert secret_tok not in caplog.text and secret_tok not in json.dumps(r_502)


def test_lifeops_shelters_validation_ssrf_503_and_offline_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_fb = IsraelLifeOpsSettings(il_shelters_live_enabled=False, il_lifeops_offline_fallback=True)
    res = shelters_il.lookup_shelters(cfg_fb, city="תל אביב", limit=3)
    assert res.ok is True and res.mode == "offline_fallback" and res.count == 3 and shelters_il.haversine_meters(32.0808, 34.781, 32.0808, 34.781) == 0
    assert all('<untrusted_data source="data_gov_il">' in s.untrusted_data for s in res.shelters)
    app = FastAPI()
    app.include_router(create_shelters_router(cfg_fb))
    with TestClient(app) as client:
        assert client.get("/api/v1/lifeops/shelters", params={"lat": 10.0, "lng": 34.8}).json()["error_code"] == s45.OREF_INVALID_INPUT
    with pytest.raises(shelters_il.ShelterLookupError) as e_ssrf:
        shelters_il.lookup_shelters(IsraelLifeOpsSettings(il_shelters_api_url="http://evil.example.com/api", il_shelters_allowed_hosts="data.gov.il"), city="תל אביב")
    assert e_ssrf.value.status_code == 403 and e_ssrf.value.error_code == s45.OREF_SHELTER_SOURCE_DENIED
    monkeypatch.setattr("services.israel_lifeops_service.shelters_il.httpx.get", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(shelters_il.ShelterLookupError) as e_503:
        shelters_il.lookup_shelters(IsraelLifeOpsSettings(il_shelters_live_enabled=True, il_lifeops_offline_fallback=False), city="תל אביב")
    assert e_503.value.status_code == 503 and e_503.value.error_code == s45.OREF_SHELTER_UPSTREAM_UNAVAILABLE


@pytest.mark.asyncio
async def test_api_gateway_sse_safe_snapshot_and_events(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _hitl(_u: str, timeout_s: float = 2.0) -> dict[str, Any]: return {"online": True, "count": 1}
    async def _pc(_s: Any) -> dict[str, Any]: return {"online": False}
    async def _oref(_s: Any, timeout_s: float = 1.5) -> dict[str, Any]:
        return {"online": True, "poller_state": "running", "mode": "offline_fallback", "active_count": 1, "active_alerts": [{"alert_id": "a1", "threat_category": "rockets", "cities": ["אשדוד"], "migun_seconds": 30, "is_all_clear": False}]}

    monkeypatch.setattr("services.api_gateway.command_center_sse._fetch_pending_hitl", _hitl)
    monkeypatch.setattr("services.api_gateway.command_center_sse._fetch_pc_bridge_status", _pc)
    monkeypatch.setattr("services.api_gateway.command_center_sse.fetch_oref_snapshot", _oref)
    snap = await build_safe_snapshot(SimpleNamespace(hitl_service_url="http://hitl", oref_alerts_service_url="http://oref", oref_alerts_enabled=True))
    assert snap["active_alerts_count"] == 1 and snap["services"]["oref_alerts"] == "online"
    names = [n for n, _ in diff_oref_sse_events(None, snap["oref"])]
    assert "oref_status" in names and "oref_alert_triggered" in names
    assert any(n == "oref_alert_cleared" for n, _ in diff_oref_sse_events(snap["oref"], {**snap["oref"], "active_count": 0, "active_alerts": []}))

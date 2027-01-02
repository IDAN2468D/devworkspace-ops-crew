"""Offline tests for Phase 49: Y/R/G State Machine, Drill Chaos (#97), Route Shield (#98), /oref v5."""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.hitl_service import handlers_phase49_oref as h49
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import HITLPolicyEngine
from services.mcp_server_service import server as mcp_server
from services.mcp_server_service import tools_oref_v5 as t97
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_registry_phase49 import (
    PHASE49_STRICT_TENANT_TOOLS,
    check_phase49_tool_role,
)
from services.notification_service.services.oref_commands import handle_oref_command
from services.notification_service.services.oref_v5_commands import (
    V5_SUBCOMMANDS,
    format_oref_v5_html_card,
    handle_oref_v5_command,
)
from services.ops_agent_service import agents_oref_suite as a52
from services.ops_agent_service.domain_router import build_domain_members, classify_domains
from shared import oref_drill_chaos as chaos
from shared import oref_route_shield as shield
from shared import oref_state_machine as sm
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER


@pytest.fixture(autouse=True)
def _clean_phase49() -> None:
    t97.reset_oref_v5_state()
    h49.reset_phase49_oref_state()
    h49.get_phase49_oref_ledger_signer().clear()


def test_registry_98_and_rbac_wiring() -> None:
    names = ("oref_drill_chaos_ops", "oref_route_shield_ops")
    assert len(TOOL_REGISTRY) == 98 and all(n in TOOL_REGISTRY for n in names)
    assert PHASE49_STRICT_TENANT_TOOLS == frozenset(names)
    assert json.loads(TestClient(mcp_server.app).get("/health").content)["tools_count"] == 98
    assert check_tool_role_permission("viewer", names[0], {"action": "run_dry_drill"})
    assert check_phase49_tool_role("viewer", names[0], {"action": "list_scenarios"})
    assert not check_phase49_tool_role("viewer", names[0], {"action": "propose_live_drill"})
    assert check_phase49_tool_role("operator", names[0], {"action": "propose_live_drill"})
    assert check_phase49_tool_role("viewer", names[1], {"action": "evaluate_route_shields"})


def test_state_machine_yrg_idempotency_and_stale_guard() -> None:
    st = sm.new_state("dan")
    st = sm.apply_event(st, {"event_id": "e1", "event_type": "early_warning", "event_ts": 100})
    assert st["color"] == "yellow" and st["sound_profile"] == "oref_early_yellow" and st["severity_hex"] == "#F59E0B"
    st = sm.apply_event(st, {"event_id": "e2", "event_type": "rocket_alert", "event_ts": 200})
    assert st["color"] == "red" and st["sound_profile"] == "oref_siren_red" and st["severity_hex"] == "#EF4444"
    dup = sm.apply_event(st, {"event_id": "e2", "event_type": "rocket_alert", "event_ts": 201})
    assert dup["ignored_duplicate"] is True and len(dup["feed"]) == 2
    stale_g = sm.apply_event(dup, {"event_id": "e-stale-g", "event_type": "all_clear", "event_ts": 150})
    assert stale_g["color"] == "red" and stale_g["ignored_stale"] is True
    stale_y = sm.apply_event(stale_g, {"event_id": "e-stale-y", "event_type": "early_warning", "event_ts": 180})
    assert stale_y["color"] == "red" and stale_y["ignored_stale"] is True
    final = sm.apply_event(stale_y, {"event_id": "e3", "event_type": "all_clear", "event_ts": 300})
    assert final["color"] == "green" and final["sound_profile"] == "oref_all_clear_green"
    assert [e["event_ts"] for e in final["feed"]] == [100.0, 200.0, 300.0]
    assert [e["sound_profile"] for e in final["feed"]] == ["oref_early_yellow", "oref_siren_red", "oref_all_clear_green"]
    assert all(e.get("action_hint_he") for e in final["feed"])
    assert sm.summarize_state(final)["safety_disclaimer"] == SAFETY_DISCLAIMER


def test_mcp97_chaos_scenarios_and_hitl_high() -> None:
    ls = t97.oref_drill_chaos_ops(action="list_scenarios", tenant_id="t1")
    expected = {"standard_y_r_g", "double_alert_dedupe", "api_outage_fallback", "stale_green_guard"}
    assert ls["ok"] and {s["id"] for s in ls["scenarios"]} == expected and ls["is_drill"] is True
    last_id = ""
    for scen in sorted(expected):
        rep = t97.oref_drill_chaos_ops(action="run_dry_drill", scenario=scen, sla_ms=1500, tenant_id="t1")
        assert rep["ok"] and rep["is_drill"] is True and rep["executed_live_alert"] is False
        assert chaos.DRILL_BANNER == rep["drill_banner"] and rep["checks"]["passed"] is True
        assert isinstance(rep["sla_passed"], bool) and all(isinstance(rep[ch], float) for ch in chaos.CHANNELS)
        assert rep["safety_disclaimer"]
        last_id = rep["report_id"]
    fetched = t97.oref_drill_chaos_ops(action="get_drill_report", report_id=last_id, tenant_id="t1")
    assert fetched["ok"] and fetched["report_id"] == last_id and fetched["is_drill"] is True
    denied = t97.oref_drill_chaos_ops(action="propose_live_drill", scenario="standard_y_r_g", caller_role="viewer")
    assert not denied["ok"] and denied["status_code"] == 403
    prop = t97.oref_drill_chaos_ops(action="propose_live_drill", scenario="standard_y_r_g", caller_role="operator")
    assert prop["ok"] and prop["hitl_action_type"] == "oref_live_drill" and prop["risk_level"] == "HIGH"
    assert prop["allow_auto_approve"] is False and prop["executed_write"] is False and prop["executed_live_alert"] is False


def test_hitl_v2_oref_live_drill_handler_and_policy() -> None:
    pol = HITLPolicyEngine().evaluate("oref_live_drill", auto_approve=True)
    assert pol.risk_level == "HIGH" and pol.ttl_seconds == 600 and pol.auto_approve_allowed is False
    assert "oref_live_drill" in WRITE_HANDLERS
    prev = build_dry_run_preview("oref_live_drill", {"tenant_id": "t1", "scenario": "standard_y_r_g"})
    assert prev["guard_allowed"] and prev["allow_auto_approve"] is False and prev["is_drill"] is True
    with pytest.raises(HTTPException) as v_err:
        h49.execute_oref_live_drill({"_auth_role": "viewer", "tenant_id": "t1", "status": "approved", "scenario": "standard_y_r_g"})
    assert v_err.value.status_code == 403
    with pytest.raises(HTTPException) as p_err:
        h49.execute_oref_live_drill({"_auth_role": "operator", "tenant_id": "t1", "status": "pending", "scenario": "standard_y_r_g"})
    assert p_err.value.status_code == 403
    out = h49.execute_oref_live_drill({"_auth_role": "operator", "tenant_id": "t1", "status": "approved", "scenario": "standard_y_r_g", "dry_run_preview": prev})
    assert out["ok"] and out["executed_write"] is False and out["executed_live_alert"] is False and out["is_drill"] is True
    assert out["ledger_receipt"]["jws_signature"] and h49.get_phase49_oref_ledger_signer().verify_chain("t1")["valid"]


def test_mcp98_route_shield_heading_dead_zones_and_voice_cue() -> None:
    origin = {"lat": 32.0800, "lng": 34.7800}
    north_400m = {"id": "sh-n", "name": "מקלט צפון", "lat": 32.0836, "lng": 34.7800}
    south_400m = {"id": "sh-s", "name": "מקלט דרום", "lat": 32.0764, "lng": 34.7800}
    res = t97.oref_route_shield_ops(action="evaluate_route_shields", heading_deg=0.0, origin=origin, waypoints=[origin], shelters=[north_400m, south_400m])
    assert res["ok"] and res["mode"] == "offline_cached" and res["ahead_count"] == 1 and res["excluded_behind_count"] == 1
    assert res["shelters"][0]["id"] == "sh-n" and res["shelters"][0]["direction"] == "ahead" and 390 <= res["shelters"][0]["distance_m"] <= 410
    assert len(res["voice_cue_he"].split()) <= shield.MAX_VOICE_WORDS
    far_route = [{"lat": 31.5000, "lng": 34.9000}, {"lat": 31.5500, "lng": 34.9500}]
    dz = t97.oref_route_shield_ops(action="detect_dead_zones", waypoints=far_route, shelters=[north_400m], max_gap_m=1200)
    assert dz["ok"] and dz["mode"] == "offline_cached" and dz["dead_zone_count"] >= 1
    assert len(dz["voice_cue_he"].split()) <= shield.MAX_VOICE_WORDS and dz["safety_disclaimer"]
    cue = t97.oref_route_shield_ops(action="voice_driving_cue", shield_result=res)
    assert cue["ok"] and cue["word_count"] <= shield.MAX_VOICE_WORDS


def test_agent52_phase49_routing_and_tools() -> None:
    assert "oref_emergency_suite" in classify_domains("/oref drill standard_y_r_g and route shield dead zone")
    members = build_domain_members(["oref_emergency_suite"], None, lambda: None)  # type: ignore[arg-type]
    assert len(members) == 1 and isinstance(members[0], a52.OrefEmergencySuiteAgent)
    assert len(members[0].tools or []) == 8
    assert json.loads(a52.oref_drill_chaos_tool(action="list_scenarios", tenant_id="t1"))["is_drill"] is True
    assert json.loads(a52.oref_route_shield_tool(action="detect_dead_zones", tenant_id="t1"))["mode"] == "offline_cached"


@pytest.mark.asyncio
async def test_telegram_oref_v5_xss_drill_banner_and_route() -> None:
    assert V5_SUBCOMMANDS == frozenset({"state", "drill", "route"})
    sent: list[str] = []

    async def _send(_cid: str, text: str, **_kw: object) -> None:
        sent.append(text)

    st = await handle_oref_command("99887766", "state dan", user_role="viewer", send_fn=_send)
    dr = await handle_oref_command("99887766", "drill standard_y_r_g", user_role="viewer", send_fn=_send)
    rt = await handle_oref_command("99887766", "route 0", user_role="viewer", send_fn=_send)
    assert all(r["ok"] and r["parse_mode"] == "HTML" and SAFETY_DISCLAIMER in r["html"] for r in (st, dr, rt))
    assert "DRILL / SIMULATION" in dr["html"] and "offline_cached" in rt["html"]
    denied = await handle_oref_v5_command("99887766", "drill", "live standard_y_r_g", user_role="viewer", send_fn=_send)
    assert not denied["ok"] and denied["status_code"] == 403
    card = format_oref_v5_html_card("drill", {"is_drill": True, "drill_banner": "<script>alert(1)</script> DRILL / SIMULATION", "scenario": "<b>s</b>", "latency_ms": {"overlay_ms": 0.1}})
    assert "<script>" not in card and "&lt;script&gt;" in card and "DRILL / SIMULATION" in card


@pytest.mark.asyncio
async def test_live_state_replay_and_route_default_radius() -> None:
    import httpx

    from services.notification_service.services.oref_v5_live import (
        fetch_live_state_summary,
        parse_and_eval_route,
    )

    def _handler(req: httpx.Request) -> httpx.Response:
        if str(req.url).endswith("/active"):
            return httpx.Response(200, json={"mode": "live", "alerts": []})
        return httpx.Response(200, json={"alerts": [{"id": "e2", "cat": "10", "title": "האירוע הסתיים", "alert_date": "2027-01-02T15:20:55+00:00", "cities": ["תל אביב"]}, {"id": "e1", "cat": "1", "title": "ירי רקטות", "alert_date": "2027-01-02T15:18:00+00:00", "cities": ["תל אביב"]}]})

    st = await fetch_live_state_summary("תל אביב", base_url="http://oref.test", transport=httpx.MockTransport(_handler))
    assert st["color"] == "green" and st["source_mode"] == "live" and st["feed_count"] == 2
    assert [e["color"] for e in st["recent_feed"]] == ["red", "green"]

    near = parse_and_eval_route(["0"])
    assert near["max_distance_m"] == 5000.0
    assert all(s["distance_m"] <= 5000 for s in near["shelters"])
    assert not any("כרמל" in s["name"] for s in near["shelters"])
    wide = parse_and_eval_route(["0", "100000"])
    assert any("כרמל" in s["name"] for s in wide["shelters"])
    rlz = parse_and_eval_route(["ראשון", "לציון", "דרום"])
    assert rlz["origin_label"] == "ראשון לציון" and rlz["heading_deg"] == 180.0
    assert rlz["ahead_count"] >= 1 and all("ראשון" in s["city"] for s in rlz["shelters"])
    with pytest.raises(ValueError):
        parse_and_eval_route(["עיר_לא_קיימת_xyz"])

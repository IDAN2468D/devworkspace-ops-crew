"""Offline unit tests for Phase 48A: Oref Policy, Readiness & Intel (MCP #92-#94, Agent #52, /oref v4a)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.hitl_service import handlers_phase48a_oref as h48
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import HITLPolicyEngine
from services.mcp_server_service import server as mcp_server
from services.mcp_server_service import tools_oref_intel as t94
from services.mcp_server_service import tools_oref_policy as t92
from services.mcp_server_service import tools_oref_readiness as t93
from services.mcp_server_service.oref_readiness_store import OrefReadinessStore
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_registry_phase48a import (
    PHASE48A_STRICT_TENANT_TOOLS,
    check_phase48a_tool_role,
)
from services.notification_service.services.oref_commands import handle_oref_command
from services.notification_service.services.oref_v4a_commands import (
    V4A_SUBCOMMANDS,
    format_oref_v4a_html_card,
    handle_oref_v4a_command,
)
from services.ops_agent_service import agents_oref_suite as a52
from services.ops_agent_service.domain_router import build_domain_members, classify_domains
from shared import schemas_phase48a_oref as s48


@pytest.fixture(autouse=True)
def _clean_phase48a() -> None:
    t92.reset_oref_policy_state()
    t93.reset_oref_readiness_state(seed=True)
    h48.reset_phase48a_oref_state()
    h48.get_phase48a_oref_ledger_signer().clear()


def test_registry_count_and_rbac_wiring() -> None:
    names = ("oref_defense_policy_ops", "oref_shelter_readiness_ops", "oref_incident_intelligence_ops")
    assert len(TOOL_REGISTRY) == 96 and all(n in TOOL_REGISTRY for n in names)
    assert PHASE48A_STRICT_TENANT_TOOLS == frozenset(names)
    assert json.loads(TestClient(mcp_server.app).get("/health").content)["tools_count"] == 96
    assert check_tool_role_permission("viewer", names[0], {"action": "get_policy"})
    assert check_phase48a_tool_role("viewer", names[0], {"action": "get_policy"})
    assert not check_phase48a_tool_role("viewer", names[0], {"action": "propose_meeting_shift"})
    assert check_phase48a_tool_role("operator", names[0], {"action": "propose_meeting_shift"})
    assert not check_phase48a_tool_role("viewer", names[1], {"action": "propose_kit_update"})
    assert check_phase48a_tool_role("operator", names[1], {"action": "propose_shelter_report"})
    assert check_phase48a_tool_role("viewer", names[2], {"action": "barrage_clusters"})


def test_mcp92_defense_policy_diff_conflicts_and_hitl() -> None:
    pol = t92.oref_defense_policy_ops(action="get_policy", district="ראשון לציון", caller_role="viewer")
    assert pol["ok"] and pol["read_only"] and not pol["executed_write"]
    assert pol["activity_level"] in {"full", "partial", "limited", "essential"}
    assert {"education", "workplace", "gatherings"} <= set(pol["guidelines"])
    assert pol["untrusted_data"].startswith('<untrusted_data source="oref_v4a">')
    assert s48.OREF_V4_OFFICIAL_URL in pol["safety_disclaimer"]
    diff = t92.oref_defense_policy_ops(action="diff_policy", district="תל אביב", caller_role="viewer")
    assert diff["ok"] and diff["diff"]["changed"] and "activity_level" in diff["diff"]["changes"]
    cf = t92.oref_defense_policy_ops(action="check_calendar_conflicts", district="תל אביב", caller_role="viewer")
    assert cf["ok"] and any(m["meeting_id"] == "mtg_101" for m in cf["conflicts"])
    denied = t92.oref_defense_policy_ops(action="propose_meeting_shift", district="תל אביב", meeting_id="mtg_101", caller_role="viewer")
    assert not denied["ok"] and denied["status_code"] == 403 and denied["error_code"] == s48.FORBIDDEN and not denied["executed_write"]
    prop = t92.oref_defense_policy_ops(action="propose_meeting_shift", district="תל אביב", meeting_id="mtg_101", caller_role="operator", reason="email a@b.co.il 050-123-4567")
    assert prop["ok"] and prop["hitl_action_type"] == s48.OREF_POLICY_MEETING_SHIFT_ACTION
    assert prop["risk_level"] == "MEDIUM" and prop["allow_auto_approve"] is False and not prop["executed_write"]
    assert prop["message"] == "pending_hitl" and "a@b.co.il" not in prop["dry_run_preview"]["reason"]
    assert "draft_message_he" in prop["dry_run_preview"] and len(t92.OREF_POLICY_HITL_PROPOSALS) == 1
    assert t92.oref_defense_policy_ops(action="get_policy", tenant_id="")["error_code"] == s48.OREF_V4_TENANT_REQUIRED


def test_mcp93_kit_expiry_tenant_isolation_shelters_and_hitl() -> None:
    store, ref = OrefReadinessStore(":memory:", seed=False), date(2027, 1, 2)
    store.upsert_item("t1", "Batteries", quantity=2, expires_on=(ref + timedelta(days=3)).isoformat())
    store.upsert_item("t1", "Meds", quantity=1, expires_on=(ref + timedelta(days=14)).isoformat())
    store.upsert_item("t1", "Water", quantity=4, expires_on=(ref + timedelta(days=30)).isoformat())
    store.upsert_item("t2", "SecretT2Item", quantity=1, expires_on=(ref + timedelta(days=1)).isoformat())
    summary = t93.oref_shelter_readiness_ops(action="kit_summary", tenant_id="t1", store=store, as_of=ref.isoformat())
    assert summary["ok"] and summary["read_only"] and len(summary["items"]) == 3
    assert all(i["name"] != "SecretT2Item" for i in summary["items"])
    exp = t93.oref_shelter_readiness_ops(action="kit_expiring", tenant_id="t1", store=store, as_of=ref.isoformat())
    assert [i["name"] for i in exp["expiring"]["urgent_3d"]] == ["Batteries"]
    assert [i["name"] for i in exp["expiring"]["soon_14d"]] == ["Meds"]
    assert [i["name"] for i in exp["expiring"]["upcoming_30d"]] == ["Water"]
    assert isinstance(exp["readiness_score"], int) and 0 <= exp["readiness_score"] <= 100
    assert t93.oref_shelter_readiness_ops(action="kit_expiring", tenant_id="", store=store)["error_code"] == s48.OREF_V4_TENANT_REQUIRED
    sh = t93.oref_shelter_readiness_ops(action="find_accessible_shelters", city="ראשון לציון", accessible_only=True, min_capacity=50)
    assert sh["ok"] and sh["shelters"] and all(x["accessible"] and x["capacity"] >= 50 for x in sh["shelters"])
    for x in sh["shelters"]:
        assert x["shelter_type"] and "deepest_floor" in x
        assert all(u.startswith("https://") for u in x["navigation_urls"].values())
    assert t93.oref_shelter_readiness_ops(action="propose_kit_update", tenant_id="t1", item_name="Water", caller_role="viewer")["status_code"] == 403
    kit_p = t93.oref_shelter_readiness_ops(action="propose_kit_update", tenant_id="t1", item_name="Water", quantity=6, caller_role="operator", store=store)
    rep_p = t93.oref_shelter_readiness_ops(action="propose_shelter_report", tenant_id="t1", shelter_id="shl-rlz-001", status="ok", note="050-555-1234", caller_role="operator", store=store)
    for p, expected in ((kit_p, s48.OREF_KIT_MUTATE_ACTION), (rep_p, s48.OREF_SHELTER_REPORT_ACTION)):
        assert p["ok"] and p["hitl_action_type"] == expected and p["risk_level"] == "MEDIUM"
        assert p["allow_auto_approve"] is False and not p["executed_write"] and p["message"] == "pending_hitl"
    assert "050-555-1234" not in rep_p["dry_run_preview"]["note"]


def test_mcp94_intel_drills_excluded_and_window_bounds() -> None:
    alerts = [
        {"id": "a1", "threat_category": "rockets", "cities": ["תל אביב"], "alert_date": "2027-01-01T10:00:00+00:00", "is_drill": False},
        {"id": "a2", "threat_category": "rockets", "cities": ["חולון"], "alert_date": "2027-01-01T10:01:30+00:00", "is_drill": False},
        {"id": "d1", "threat_category": "rockets", "cities": ["חיפה"], "alert_date": "2027-01-01T10:02:00+00:00", "is_drill": True},
        {"id": "ac", "threat_category": "all_clear", "cities": ["תל אביב"], "alert_date": "2027-01-01T10:10:00+00:00", "is_drill": False, "is_all_clear": True},
    ]
    cl = t94.oref_incident_intelligence_ops(action="barrage_clusters", days=7, cluster_window_seconds=180, alerts=alerts)
    assert cl["ok"] and cl["read_only"] and not cl["executed_write"] and len(cl["clusters"]) == 1
    assert cl["clusters"][0]["alert_count"] == 2 and "חיפה" not in cl["clusters"][0]["cities"] and cl["avg_alerts_per_barrage"] == 2.0
    rec = t94.oref_incident_intelligence_ops(action="recovery_stats", alerts=alerts)
    assert rec["ok"] and rec["recovery_stats"]["sample_count"] == 1 and rec["recovery_stats"]["avg_recovery_seconds"] == 600.0
    win = t94.oref_incident_intelligence_ops(action="safe_windows", alerts=alerts)
    assert win["ok"] and win["safe_windows"] and s48.OREF_V4_OFFICIAL_URL in win["safety_disclaimer"]
    dig = t94.oref_incident_intelligence_ops(action="weekly_digest", alerts=alerts)
    assert dig["ok"] and dig["weekly_digest"]["total_alerts"] == 2
    for kw in ({"days": 91}, {"limit": 501}):
        bad = t94.oref_incident_intelligence_ops(action="barrage_clusters", **kw)
        assert not bad["ok"] and bad["status_code"] == 400 and bad["error_code"] == s48.OREF_V4_WINDOW_EXCEEDED
        assert s48.OREF_V4_OFFICIAL_URL in bad["safety_disclaimer"]


def test_hitl_v2_policies_handlers_and_ledger_receipts() -> None:
    engine = HITLPolicyEngine()
    cases = (
        (s48.OREF_POLICY_MEETING_SHIFT_ACTION, h48.execute_oref_policy_meeting_shift, {"meeting_id": "mtg_101", "district": "תל אביב"}),
        (s48.OREF_KIT_MUTATE_ACTION, h48.execute_oref_kit_mutate, {"item_name": "Water", "quantity": 4}),
        (s48.OREF_SHELTER_REPORT_ACTION, h48.execute_oref_shelter_report, {"shelter_id": "shl-rlz-001", "shelter_status": "ok"}),
    )
    for act, fn, extra in cases:
        pol = engine.evaluate(act, auto_approve=True)
        assert pol.risk_level == "MEDIUM" and pol.ttl_seconds == 900 and pol.auto_approve_allowed is False and act in WRITE_HANDLERS
        prev = build_dry_run_preview(act, {"tenant_id": "t1", "note": "050-111-2222 chat_id=99887766", **extra})
        assert prev["guard_allowed"] and prev["allow_auto_approve"] is False and "050-111-2222" not in prev["draft_message_he"]
        with pytest.raises(HTTPException) as viewer_err:
            fn({"_auth_role": "viewer", "tenant_id": "t1", "status": "approved", **extra})
        assert viewer_err.value.status_code == 403
        with pytest.raises(HTTPException) as pend_err:
            fn({"_auth_role": "operator", "tenant_id": "t1", "status": "pending", **extra})
        assert pend_err.value.status_code == 403
        out = fn({"_auth_role": "operator", "tenant_id": "t1", "status": "approved", "dry_run_preview": prev, **extra})
        assert out["ok"] and not out["executed_write"] and out["allow_auto_approve"] is False and out["ledger_receipt"]["jws_signature"]
    assert len(h48.EXECUTED_PHASE48A_OREF_ACTIONS) == 3 and h48.get_phase48a_oref_ledger_signer().verify_chain("t1")["valid"]


def test_agent52_bilingual_routing_and_tool_calls() -> None:
    assert "oref_emergency_suite" in classify_domains("Check Pikud HaOref defense policy and expiring mamad kit")
    assert "oref_emergency_suite" in classify_domains("בדוק מדיניות התגוננות, תיק חירום וחלונות שקט")
    members = build_domain_members(["oref_emergency_suite"], None, lambda: None)  # type: ignore[arg-type]
    assert len(members) == 1 and isinstance(members[0], a52.OrefEmergencySuiteAgent)
    assert json.loads(a52.oref_policy_tool(action="get_policy", district="תל אביב"))["ok"]
    assert json.loads(a52.oref_readiness_tool(action="kit_summary", tenant_id="default"))["ok"]
    assert json.loads(a52.oref_intel_tool(action="barrage_clusters", days=7))["ok"]
    assert json.loads(a52.oref_intel_tool(action="barrage_clusters", days=120))["error_code"] == s48.OREF_V4_WINDOW_EXCEEDED


@pytest.mark.asyncio
async def test_telegram_oref_v4a_xss_pii_rbac_and_disclaimer() -> None:
    assert V4A_SUBCOMMANDS == frozenset({"policy", "kit", "intel"})
    sent: list[str] = []

    async def _send(_cid: str, text: str, **_kw: object) -> None:
        sent.append(text)

    pol = await handle_oref_command("99887766", "policy ראשון לציון", user_role="viewer", send_fn=_send)
    kit = await handle_oref_command("99887766", "kit summary", user_role="viewer", send_fn=_send)
    intel = await handle_oref_command("99887766", "intel clusters 7", user_role="viewer", send_fn=_send)
    assert all(r["ok"] and r["parse_mode"] == "HTML" and s48.OREF_V4_OFFICIAL_URL in r["html"] for r in (pol, kit, intel))
    denied = await handle_oref_v4a_command("99887766", "policy", "shift mtg_101", user_role="viewer", send_fn=_send)
    assert not denied["ok"] and denied["status_code"] == 403 and denied["error_code"] == s48.FORBIDDEN
    bad_chat = await handle_oref_v4a_command("bad chat!", "policy", "", user_role="viewer", send_fn=_send)
    assert not bad_chat["ok"] and bad_chat["status_code"] == 400
    card = format_oref_v4a_html_card("policy", {"district": "<script>alert(1)</script> 050-123-4567 a@b.co.il", "chat_id": "99887766", "activity_level": "limited"})
    assert "<script>" not in card and "&lt;script&gt;" in card and "050-123-4567" not in card and "a@b.co.il" not in card and "99887766" not in card

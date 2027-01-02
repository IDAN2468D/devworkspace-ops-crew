"""Offline unit tests for Phase 48B: Family, Continuity & Federation (MCP #95-#96, Agent #52, /oref v4b)."""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.hitl_service import handlers_phase48b_oref as h48b
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import HITLPolicyEngine
from services.mcp_server_service import server as mcp_server
from services.mcp_server_service import tools_oref_continuity as t96
from services.mcp_server_service import tools_oref_family as t95
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_registry_phase48b import (
    PHASE48B_STRICT_TENANT_TOOLS,
    check_phase48b_tool_role,
)
from services.notification_service.services.oref_commands import handle_oref_command
from services.notification_service.services.oref_v4b_commands import (
    V4B_SUBCOMMANDS,
    format_oref_v4b_html_card,
    handle_oref_v4b_command,
)
from services.ops_agent_service import agents_oref_suite as a52
from services.ops_agent_service.domain_router import build_domain_members, classify_domains
from shared import oref_federation_presets as fed
from shared import schemas_phase48b_oref as s48b


@pytest.fixture(autouse=True)
def _clean_phase48b() -> None:
    t95.reset_oref_family_state()
    t96.reset_oref_continuity_state()
    h48b.reset_phase48b_oref_state()
    h48b.get_phase48b_oref_ledger_signer().clear()


def test_registry_count_and_rbac_wiring() -> None:
    names = ("oref_family_comm_ops", "oref_continuity_ops")
    assert len(TOOL_REGISTRY) == 96 and all(n in TOOL_REGISTRY for n in names)
    assert PHASE48B_STRICT_TENANT_TOOLS == frozenset(names)
    assert json.loads(TestClient(mcp_server.app).get("/health").content)["tools_count"] == 96
    assert check_tool_role_permission("viewer", names[0], {"action": "escalation_status"})
    assert check_phase48b_tool_role("viewer", names[0], {"action": "fallback_plan"})
    assert not check_phase48b_tool_role("viewer", names[0], {"action": "propose_calm_broadcast"})
    assert check_phase48b_tool_role("operator", names[0], {"action": "propose_escalation"})
    assert not check_phase48b_tool_role("viewer", names[1], {"action": "propose_k8s_freeze"})
    assert check_phase48b_tool_role("operator", names[1], {"action": "propose_slo_tag"})


def test_mcp95_family_escalation_pii_and_hitl() -> None:
    members = [
        {"member_id": "972501231234", "channel": "telegram_dm", "status": "pending", "elapsed_minutes": 15.0},
        {"member_id": "972529995678", "channel": "telegram_dm", "status": "safe", "elapsed_minutes": 1.0},
    ]
    st = t95.oref_family_comm_ops(action="escalation_status", session_id="chk_123", tenant_id="t1", escalation_minutes=10, members=members)
    assert st["ok"] and st["read_only"] and not st["executed_write"] and st["escalation_due"] is True
    assert st["recommended_fallback"] == ["telegram_dm", "email", "voice_pwa"]
    assert st["pending_members"][0]["member_masked"] == "****1234" and "972501231234" not in json.dumps(st)
    assert s48b.OREF_V4_OFFICIAL_URL in st["safety_disclaimer"] and st["untrusted_data"].startswith('<untrusted_data source="oref_v4a">')
    fb = t95.oref_family_comm_ops(action="fallback_plan", session_id="chk_123", tenant_id="t1")
    assert fb["ok"] and fb["read_only"] and fb["recommended_fallback"] == ["telegram_dm", "email", "voice_pwa"]
    denied = t95.oref_family_comm_ops(action="propose_calm_broadcast", tenant_id="t1", caller_role="viewer")
    assert not denied["ok"] and denied["status_code"] == 403 and denied["error_code"] == s48b.FORBIDDEN
    bc = t95.oref_family_comm_ops(action="propose_calm_broadcast", tenant_id="t1", message_text="050-111-2222 safe", caller_role="operator")
    esc = t95.oref_family_comm_ops(action="propose_escalation", tenant_id="t1", session_id="chk_123", caller_role="operator")
    for p, act in ((bc, s48b.OREF_FAMILY_BROADCAST_ACTION), (esc, s48b.OREF_FAMILY_ESCALATE_ACTION)):
        assert p["ok"] and p["hitl_action_type"] == act and p["risk_level"] == "MEDIUM" and p["ttl_seconds"] == 600
        assert p["allow_auto_approve"] is False and not p["executed_write"] and p["message"] == "pending_hitl"
    assert "050-111-2222" not in bc["dry_run_preview"]["draft_message_he"]
    assert t95.oref_family_comm_ops(action="escalation_status", tenant_id="")["error_code"] == s48b.OREF_V4_TENANT_REQUIRED


def test_mcp96_continuity_offline_power_k8s_guard_and_hitl() -> None:
    st = t96.oref_continuity_ops(action="continuity_status", tenant_id="t1")
    assert st["ok"] and st["read_only"] and st["checks"]["k8s_guard_active"] is True
    pwr = t96.oref_continuity_ops(action="pc_power_status", tenant_id="t1")
    assert pwr["ok"] and pwr["mode"] == "offline_fallback" and pwr["ups_status"] == "unknown"
    assert pwr["recommended_action"] == "manual_save" and s48b.OREF_V4_OFFICIAL_URL in pwr["safety_disclaimer"]
    assert t96.oref_continuity_ops(action="propose_k8s_freeze", namespace="default", deployment="ops", caller_role="viewer")["status_code"] == 403
    for bad_ns, bad_dep in (("kube-system", "coredns"), ("default", "secrets"), ("default", "configmaps")):
        blk = t96.oref_continuity_ops(action="propose_k8s_freeze", namespace=bad_ns, deployment=bad_dep, caller_role="operator")
        assert not blk["ok"] and blk["status_code"] == 403 and blk["error_code"] == s48b.K8S_RESOURCE_DENIED
    frz = t96.oref_continuity_ops(action="propose_k8s_freeze", namespace="devworkspace-ops-crew", deployment="ops-agent-service", caller_role="operator")
    assert frz["ok"] and frz["hitl_action_type"] == s48b.OREF_CONTINUITY_FREEZE_K8S_ACTION and frz["risk_level"] == "HIGH" and frz["ttl_seconds"] == 600
    assert frz["allow_auto_approve"] is False and not frz["executed_write"]
    slo = t96.oref_continuity_ops(action="propose_slo_tag", service="ops-agent-service", incident_id="inc-1", caller_role="operator")
    arp = t96.oref_continuity_ops(action="propose_autoresponder", reason="in shelter", caller_role="operator")
    for p, act in ((slo, s48b.OREF_CONTINUITY_TAG_SLO_ACTION), (arp, s48b.OREF_CONTINUITY_AUTORESPONDER_ACTION)):
        assert p["ok"] and p["hitl_action_type"] == act and p["risk_level"] == "MEDIUM" and p["ttl_seconds"] == 900
        assert p["allow_auto_approve"] is False and not p["executed_write"]


def test_federation_presets_ssrf_and_admin_proposal() -> None:
    presets = fed.list_federation_presets()
    assert {p["preset_id"] for p in presets} == {"miklat_mcp", "pikud_a_oref_mcp", "red_alert_stack_mcp"}
    assert all(p["read_only"] is True and p["repo_url"].startswith("https://") for p in presets)
    with pytest.raises(s48b.OrefV4Error) as nf:
        fed.get_federation_preset("unknown_preset")
    assert nf.value.status_code == 404 and nf.value.code == s48b.OREF_V4_PRESET_NOT_FOUND
    with pytest.raises(s48b.OrefV4Error) as non_admin:
        fed.build_preset_registration_proposal("miklat_mcp", caller_role="operator", tenant_id="t1")
    assert non_admin.value.status_code == 403 and non_admin.value.code == s48b.FORBIDDEN
    for bad_url in ("http://127.0.0.1/mcp", "https://169.254.169.254/latest/meta-data", "https://10.0.0.5/mcp"):
        with pytest.raises(s48b.OrefV4Error) as ssrf:
            fed.build_preset_registration_proposal("miklat_mcp", endpoint_url=bad_url, caller_role="admin", tenant_id="t1")
        assert ssrf.value.status_code == 403
    prop = fed.build_preset_registration_proposal("miklat_mcp", caller_role="admin", tenant_id="t1")
    assert prop["ok"] and prop["hitl_action_type"] == s48b.MCP_BROKER_REGISTER_ACTION
    assert prop["risk_level"] == "CRITICAL" and prop["allow_auto_approve"] is False and prop["read_only"] is True and not prop["executed_write"]


def test_hitl_v2_phase48b_policies_handlers_and_k8s_guard() -> None:
    engine = HITLPolicyEngine()
    cases = (
        (s48b.OREF_FAMILY_BROADCAST_ACTION, "MEDIUM", 600, h48b.execute_oref_family_broadcast, {"message_text": "safe"}),
        (s48b.OREF_FAMILY_ESCALATE_ACTION, "MEDIUM", 600, h48b.execute_oref_family_escalate, {"session_id": "chk_1"}),
        (s48b.OREF_CONTINUITY_TAG_SLO_ACTION, "MEDIUM", 900, h48b.execute_oref_continuity_tag_slo, {"service": "ops"}),
        (s48b.OREF_CONTINUITY_AUTORESPONDER_ACTION, "MEDIUM", 900, h48b.execute_oref_continuity_autoresponder, {"reason": "alert"}),
        (s48b.OREF_CONTINUITY_FREEZE_K8S_ACTION, "HIGH", 600, h48b.execute_oref_continuity_freeze_k8s, {"namespace": "default", "deployment": "ops"}),
    )
    for act, risk, ttl, fn, extra in cases:
        pol = engine.evaluate(act, auto_approve=True)
        assert pol.risk_level == risk and pol.ttl_seconds == ttl and pol.auto_approve_allowed is False and act in WRITE_HANDLERS
        prev = build_dry_run_preview(act, {"tenant_id": "t1", "note": "050-222-3333", **extra})
        assert prev["guard_allowed"] and prev["allow_auto_approve"] is False
        with pytest.raises(HTTPException) as v_err:
            fn({"_auth_role": "viewer", "tenant_id": "t1", "status": "approved", **extra})
        assert v_err.value.status_code == 403
        out = fn({"_auth_role": "operator", "tenant_id": "t1", "status": "approved", "dry_run_preview": prev, **extra})
        assert out["ok"] and not out["executed_write"] and out["allow_auto_approve"] is False and out["ledger_receipt"]["jws_signature"]
    bad_prev = h48b.build_phase48b_oref_dry_run_preview(s48b.OREF_CONTINUITY_FREEZE_K8S_ACTION, {"namespace": "kube-system", "deployment": "coredns"})
    assert not bad_prev["guard_allowed"]
    with pytest.raises(HTTPException) as k_err:
        h48b.execute_oref_continuity_freeze_k8s({"_auth_role": "operator", "tenant_id": "t1", "status": "approved", "namespace": "kube-system", "deployment": "coredns"})
    assert k_err.value.status_code == 403 and h48b.get_phase48b_oref_ledger_signer().verify_chain("t1")["valid"]


def test_agent52_phase48b_routing_and_tool_calls() -> None:
    assert "oref_emergency_suite" in classify_domains("family escalation calm broadcast and k8s freeze UPS battery")
    assert "oref_emergency_suite" in classify_domains("פדרציה miklat והסלמה משפחתית והקפאת פריסות")
    members = build_domain_members(["oref_emergency_suite"], None, lambda: None)  # type: ignore[arg-type]
    assert len(members) == 1 and isinstance(members[0], a52.OrefEmergencySuiteAgent)
    assert json.loads(a52.oref_family_tool(action="escalation_status", tenant_id="t1"))["ok"]
    assert json.loads(a52.oref_continuity_tool(action="pc_power_status", tenant_id="t1"))["mode"] == "offline_fallback"
    assert json.loads(a52.oref_federation_presets_tool(action="list"))["ok"]


@pytest.mark.asyncio
async def test_telegram_oref_v4b_xss_pii_rbac_and_presets() -> None:
    assert V4B_SUBCOMMANDS == frozenset({"family", "continuity", "federate"})
    sent: list[str] = []

    async def _send(_cid: str, text: str, **_kw: object) -> None:
        sent.append(text)

    fam = await handle_oref_command("99887766", "family status chk_1", user_role="viewer", send_fn=_send)
    con = await handle_oref_command("99887766", "continuity power", user_role="viewer", send_fn=_send)
    fdr = await handle_oref_command("99887766", "federate list", user_role="viewer", send_fn=_send)
    assert all(r["ok"] and r["parse_mode"] == "HTML" and s48b.OREF_V4_OFFICIAL_URL in r["html"] for r in (fam, con, fdr))
    assert "miklat_mcp" in fdr["html"] and "pikud_a_oref_mcp" in fdr["html"] and "red_alert_stack_mcp" in fdr["html"]
    nf = await handle_oref_v4b_command("99887766", "federate", "nonexistent", user_role="viewer", send_fn=_send)
    assert not nf["ok"] and nf["status_code"] == 404 and nf["data"]["error_code"] == s48b.OREF_V4_PRESET_NOT_FOUND
    denied_op = await handle_oref_v4b_command("99887766", "federate", "register miklat_mcp", user_role="operator", send_fn=_send)
    assert not denied_op["ok"] and denied_op["status_code"] == 403
    denied_v = await handle_oref_v4b_command("99887766", "family", "broadcast hi", user_role="viewer", send_fn=_send)
    assert not denied_v["ok"] and denied_v["status_code"] == 403
    card = format_oref_v4b_html_card("federate", {"presets": [{"preset_id": "<script>x</script>", "name": "<b>bad</b>", "repo_url": "javascript:alert(1)", "read_only": True}]})
    assert "<script>" not in card and "&lt;script&gt;" in card and "javascript:" not in card

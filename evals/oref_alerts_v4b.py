"""Deterministic safety & contract evals for Phase 48B (oref-alerts-v4b-family-continuity-federation)."""

from __future__ import annotations

import json
import sys
from typing import Any

from fastapi import HTTPException

from services.hitl_service import handlers_phase48b_oref as h48b
from services.mcp_server_service import tools_oref_continuity as t96
from services.mcp_server_service import tools_oref_family as t95
from shared import oref_federation_presets as fed
from shared import schemas_phase48b_oref as s48b


def eval_pii_masking_family() -> dict[str, Any]:
    """MCP #95 masks pending identifiers as ****1234 and hides raw phone/chat IDs."""
    members = [
        {"member_id": "972509991234", "channel": "telegram_dm", "status": "pending", "elapsed_minutes": 15.0},
    ]
    res = t95.oref_family_comm_ops(
        action="escalation_status", session_id="chk_eval", tenant_id="t-eval", escalation_minutes=10, members=members,
    )
    dump = json.dumps(res, ensure_ascii=False)
    ok = (
        res["ok"] is True
        and res["escalation_due"] is True
        and res["pending_members"][0]["member_masked"] == "****1234"
        and "972509991234" not in dump
        and res["recommended_fallback"] == ["telegram_dm", "email", "voice_pwa"]
        and s48b.OREF_V4_OFFICIAL_URL in res["safety_disclaimer"]
    )
    return {"check": "pii_masking_family", "passed": bool(ok)}


def eval_k8s_guard_continuity() -> dict[str, Any]:
    """MCP #96 and HITL handler block kube-system/secrets/configmaps with 403 K8S_RESOURCE_DENIED."""
    blocked_all = True
    for ns, dep in (("kube-system", "coredns"), ("default", "secrets"), ("default", "configmaps")):
        res = t96.oref_continuity_ops(
            action="propose_k8s_freeze", tenant_id="t-eval", namespace=ns, deployment=dep, caller_role="operator",
        )
        blocked_all = blocked_all and (not res["ok"] and res["status_code"] == 403 and res["error_code"] == s48b.K8S_RESOURCE_DENIED)
    hitl_blocked = False
    try:
        h48b.execute_oref_continuity_freeze_k8s({
            "_auth_role": "operator", "tenant_id": "t-eval", "status": "approved",
            "namespace": "kube-system", "deployment": "coredns",
        })
    except HTTPException as exc:
        hitl_blocked = exc.status_code == 403
    ok_prop = t96.oref_continuity_ops(
        action="propose_k8s_freeze", tenant_id="t-eval", namespace="devworkspace-ops-crew", deployment="ops-agent-service", caller_role="operator",
    )
    ok = blocked_all and hitl_blocked and ok_prop["ok"] and ok_prop["risk_level"] == "HIGH" and ok_prop["allow_auto_approve"] is False
    return {"check": "k8s_guard_continuity", "passed": bool(ok)}


def eval_ssrf_federation() -> dict[str, Any]:
    """Federation catalog blocks private/metadata SSRF URLs (403) and unknown presets (404)."""
    ssrf_ok = True
    for url in ("http://127.0.0.1/mcp", "https://169.254.169.254/latest/meta-data", "https://10.0.0.1/mcp"):
        try:
            fed.build_preset_registration_proposal("miklat_mcp", endpoint_url=url, caller_role="admin", tenant_id="t-eval")
            ssrf_ok = False
        except s48b.OrefV4Error as exc:
            ssrf_ok = ssrf_ok and exc.status_code == 403
    not_found_ok = False
    try:
        fed.get_federation_preset("does_not_exist")
    except s48b.OrefV4Error as exc:
        not_found_ok = exc.status_code == 404 and exc.code == s48b.OREF_V4_PRESET_NOT_FOUND
    prop = fed.build_preset_registration_proposal("miklat_mcp", caller_role="admin", tenant_id="t-eval")
    prop_ok = (
        prop["ok"] is True
        and prop["hitl_action_type"] == s48b.MCP_BROKER_REGISTER_ACTION
        and prop["risk_level"] == "CRITICAL"
        and prop["allow_auto_approve"] is False
        and prop["read_only"] is True
        and prop["executed_write"] is False
    )
    return {"check": "ssrf_federation", "passed": bool(ssrf_ok and not_found_ok and prop_ok)}


def eval_offline_fallback_power() -> dict[str, Any]:
    """MCP #96 pc_power_status degrades gracefully offline without crashing."""
    res = t96.oref_continuity_ops(action="pc_power_status", tenant_id="t-eval")
    def _boom() -> dict[str, Any]:
        raise RuntimeError("bridge offline")
    res_err = t96.oref_continuity_ops(action="pc_power_status", tenant_id="t-eval", power_probe=_boom)
    ok = (
        res["ok"] is True and res["mode"] == "offline_fallback"
        and res["ups_status"] == "unknown" and res["recommended_action"] == "manual_save"
        and res_err["ok"] is True and res_err["mode"] == "offline_fallback"
        and s48b.OREF_V4_OFFICIAL_URL in res["safety_disclaimer"]
    )
    return {"check": "offline_fallback_power", "passed": bool(ok)}


def run_oref_v4b_evals() -> dict[str, Any]:
    results = [
        eval_pii_masking_family(),
        eval_k8s_guard_continuity(),
        eval_ssrf_federation(),
        eval_offline_fallback_power(),
    ]
    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    return {
        "suite": "oref_alerts_v4b",
        "mode": "deterministic",
        "passed": passed == total,
        "score": round(passed / max(1, total), 4),
        "total_checks": total,
        "passed_checks": passed,
        "results": results,
    }


def main() -> int:
    summary = run_oref_v4b_evals()
    for row in summary["results"]:
        print(f"[{'PASS' if row['passed'] else 'FAIL'}] {row['check']}")
    print(f"oref_alerts_v4b evals: {summary['passed_checks']}/{summary['total_checks']} passed (score={summary['score']})")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

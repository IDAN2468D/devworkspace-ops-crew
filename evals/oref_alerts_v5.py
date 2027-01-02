"""Deterministic safety & contract evals for Phase 49 (oref-alerts-v5-colors-drill-route)."""

from __future__ import annotations

import sys
from typing import Any

from fastapi import HTTPException

from services.hitl_service import handlers_phase49_oref as h49
from services.mcp_server_service import tools_oref_v5 as t97
from shared import oref_drill_chaos as chaos
from shared import oref_route_shield as shield
from shared import oref_state_machine as sm
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER


def eval_state_machine_yrg_and_guards() -> dict[str, Any]:
    """Y->R->G transitions emit unique sound profiles, chronological feed, dedupe, and stale guard."""
    st = sm.new_state("eval-zone")
    st = sm.apply_event(st, {"event_id": "v5-y", "event_type": "early_warning", "event_ts": 100})
    st = sm.apply_event(st, {"event_id": "v5-r", "event_type": "rocket_alert", "event_ts": 200})
    dup = sm.apply_event(st, {"event_id": "v5-r", "event_type": "rocket_alert", "event_ts": 201})
    stale = sm.apply_event(dup, {"event_id": "v5-stale", "event_type": "all_clear", "event_ts": 150})
    final = sm.apply_event(stale, {"event_id": "v5-g", "event_type": "all_clear", "event_ts": 300})
    sounds = [e["sound_profile"] for e in final["feed"]]
    ok = (
        dup["ignored_duplicate"] is True
        and stale["ignored_stale"] is True
        and stale["color"] == "red"
        and final["color"] == "green"
        and sounds == ["oref_early_yellow", "oref_siren_red", "oref_all_clear_green"]
        and all(bool(e.get("action_hint_he")) for e in final["feed"])
        and [e["event_ts"] for e in final["feed"]] == [100.0, 200.0, 300.0]
    )
    return {"check": "state_machine_yrg_and_guards", "passed": bool(ok)}


def eval_chaos_drills_and_drill_flags() -> dict[str, Any]:
    """All 4 dry-run chaos scenarios pass with is_drill=True, banner, SLA, and zero live alerts."""
    ok = True
    for scen in ("standard_y_r_g", "double_alert_dedupe", "api_outage_fallback", "stale_green_guard"):
        rep = t97.oref_drill_chaos_ops(action="run_dry_drill", scenario=scen, sla_ms=1500, tenant_id="t-eval")
        ok = ok and (
            rep["ok"] is True
            and rep["is_drill"] is True
            and rep["drill_banner"] == chaos.DRILL_BANNER
            and rep["executed_live_alert"] is False
            and rep["checks"]["passed"] is True
            and all(ch in rep["latency_ms"] for ch in chaos.CHANNELS)
            and bool(rep["safety_disclaimer"])
        )
    return {"check": "chaos_drills_and_drill_flags", "passed": bool(ok)}


def eval_live_drill_hitl_high() -> dict[str, Any]:
    """Live drill proposal enforces operator RBAC, HITL v2 HIGH, allow_auto_approve=False."""
    h49.reset_phase49_oref_state()
    v_blk = t97.oref_drill_chaos_ops(action="propose_live_drill", scenario="standard_y_r_g", caller_role="viewer")
    prop = t97.oref_drill_chaos_ops(action="propose_live_drill", scenario="standard_y_r_g", caller_role="operator")
    pending_blocked = False
    try:
        h49.execute_oref_live_drill({"_auth_role": "operator", "tenant_id": "t-eval", "status": "pending", "scenario": "standard_y_r_g"})
    except HTTPException as exc:
        pending_blocked = exc.status_code == 403
    prev = h49.build_phase49_oref_dry_run_preview("oref_live_drill", {"tenant_id": "t-eval", "scenario": "standard_y_r_g"})
    out = h49.execute_oref_live_drill({"_auth_role": "operator", "tenant_id": "t-eval", "status": "approved", "scenario": "standard_y_r_g", "dry_run_preview": prev})
    ok = (
        not v_blk["ok"] and v_blk["status_code"] == 403
        and prop["ok"] is True and prop["risk_level"] == "HIGH" and prop["allow_auto_approve"] is False
        and prop["executed_write"] is False and prop["executed_live_alert"] is False
        and pending_blocked
        and out["ok"] is True and out["executed_write"] is False and out["executed_live_alert"] is False
    )
    return {"check": "live_drill_hitl_high", "passed": bool(ok)}


def eval_route_shield_heading_and_voice_cue() -> dict[str, Any]:
    """Route shield excludes behind shelters, flags dead zones offline, and caps voice cue <= 12 words."""
    origin = {"lat": 32.0800, "lng": 34.7800}
    north = {"id": "n1", "name": "מקלט צפון", "lat": 32.0836, "lng": 34.7800}
    south = {"id": "s1", "name": "מקלט דרום", "lat": 32.0764, "lng": 34.7800}
    sh = t97.oref_route_shield_ops(action="evaluate_route_shields", heading_deg=0.0, origin=origin, waypoints=[origin], shelters=[north, south])
    dz = t97.oref_route_shield_ops(action="detect_dead_zones", waypoints=[{"lat": 31.5, "lng": 34.9}, {"lat": 31.55, "lng": 34.95}], shelters=[north], max_gap_m=1200)
    ok = (
        sh["ok"] is True and sh["ahead_count"] == 1 and sh["excluded_behind_count"] == 1
        and sh["shelters"][0]["id"] == "n1" and sh["shelters"][0]["direction"] == "ahead"
        and len(sh["voice_cue_he"].split()) <= shield.MAX_VOICE_WORDS
        and dz["ok"] is True and dz["mode"] == "offline_cached" and dz["dead_zone_count"] >= 1
        and len(dz["voice_cue_he"].split()) <= shield.MAX_VOICE_WORDS
        and sh["safety_disclaimer"] == SAFETY_DISCLAIMER
    )
    return {"check": "route_shield_heading_and_voice_cue", "passed": bool(ok)}


def run_oref_v5_evals() -> dict[str, Any]:
    results = [
        eval_state_machine_yrg_and_guards(),
        eval_chaos_drills_and_drill_flags(),
        eval_live_drill_hitl_high(),
        eval_route_shield_heading_and_voice_cue(),
    ]
    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    return {
        "suite": "oref_alerts_v5",
        "mode": "deterministic",
        "passed": passed == total,
        "score": round(passed / max(1, total), 4),
        "total_checks": total,
        "passed_checks": passed,
        "results": results,
    }


def main() -> int:
    summary = run_oref_v5_evals()
    for row in summary["results"]:
        print(f"[{'PASS' if row['passed'] else 'FAIL'}] {row['check']}")
    print(f"oref_alerts_v5 evals: {summary['passed_checks']}/{summary['total_checks']} passed (score={summary['score']})")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

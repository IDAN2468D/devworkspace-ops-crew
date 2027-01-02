"""Deterministic safety & contract evals for Phase 47 (oref-alerts-v3)."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from services.mcp_server_service.tools_oref_alerts import InMemoryOrefAlertsClient, oref_alerts_ops
from services.notification_service.services.oref_ha_webhook import build_ha_webhook_payload
from services.notification_service.services.oref_meeting_guard import build_meeting_pause_proposal
from services.oref_alerts_service.client import build_alert_from_payload
from services.oref_alerts_service.v3_corridor import build_voice_status, evaluate_corridor_alerts
from services.oref_alerts_service.v3_store import OrefV3StateStore
from shared.oref_playbooks_data import get_playbook
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, OrefAlertError
from shared.schemas_phase47_oref import (
    OREF_CHECKIN_NOT_FOUND,
    CheckInCreateRequest,
    GeofenceUpsertRequest,
    MeetingPauseProposalRequest,
)


def eval_playbooks_and_voice_status() -> dict[str, Any]:
    pb = get_playbook("earthquake")
    alert = build_alert_from_payload({"id": "ev3-1", "cat": "1", "title": "ירי", "desc": "ד", "data": ["תל אביב"]})
    voice = build_voice_status([alert], city="תל אביב")
    ok = (
        pb["official_url"] == "https://www.oref.org.il"
        and len(pb["steps_he"]) >= 2
        and voice.active is True
        and voice.safety_disclaimer == SAFETY_DISCLAIMER
        and "<untrusted_data" in voice.untrusted_data
    )
    return {"check": "playbooks_and_voice_status", "passed": bool(ok)}


def eval_checkin_isolation_and_geofence_bounds() -> dict[str, Any]:
    store = OrefV3StateStore()
    ses = store.create_checkin("t1", CheckInCreateRequest(chat_id="99887766", expected_participants=2))
    isolated = False
    try:
        store.get_checkin("t2", ses.session_id)
    except OrefAlertError as exc:
        isolated = exc.code == OREF_CHECKIN_NOT_FOUND and exc.status_code == 404
    bad_geo = False
    try:
        store.upsert_geofence("t1", GeofenceUpsertRequest(chat_id="123456", lat=50.0, lng=10.0))
    except OrefAlertError as exc:
        bad_geo = exc.status_code == 400
    return {"check": "checkin_isolation_and_geofence_bounds", "passed": bool(isolated and bad_geo and ses.chat_id_masked == "****7766")}


def eval_corridor_and_ha_scenes() -> dict[str, Any]:
    recent = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    rep = evaluate_corridor_alerts(
        [{"cities": ["לוד"], "alert_date": recent, "is_drill": False, "threat_category": "rockets"}],
        route_cities=["תל אביב"],
        include_airport=True,
    )
    clr = build_ha_webhook_payload("oref.alert.cleared", {"threat_category": "all_clear"})
    return {
        "check": "corridor_and_ha_scenes",
        "passed": bool(rep.airport_status == "active" and clr["scene_hint"] == "all_clear_green" and clr["previous_scene_restore"] is True),
    }


def eval_meeting_hitl_and_mcp_v3() -> dict[str, Any]:
    prop = build_meeting_pause_proposal(
        MeetingPauseProposalRequest(meeting_title="Sync", threat_category="rockets", cities=["אשדוד"]),
    )
    mcp_res = oref_alerts_ops(action="playbooks", city="rockets", caller_role="viewer", client=InMemoryOrefAlertsClient())
    ok = (
        prop["allow_auto_approve"] is False
        and prop["executed_write"] is False
        and mcp_res["ok"] is True
        and mcp_res["read_only"] is True
    )
    return {"check": "meeting_hitl_and_mcp_v3", "passed": bool(ok)}


def run_oref_v3_evals() -> dict[str, Any]:
    results = [
        eval_playbooks_and_voice_status(),
        eval_checkin_isolation_and_geofence_bounds(),
        eval_corridor_and_ha_scenes(),
        eval_meeting_hitl_and_mcp_v3(),
    ]
    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    return {
        "suite": "oref_alerts_v3",
        "mode": "deterministic",
        "passed": passed == total,
        "score": round(passed / max(1, total), 4),
        "total_checks": total,
        "passed_checks": passed,
        "results": results,
    }


def main() -> int:
    summary = run_oref_v3_evals()
    for row in summary["results"]:
        print(f"[{'PASS' if row['passed'] else 'FAIL'}] {row['check']}")
    print(f"oref_alerts_v3 evals: {summary['passed_checks']}/{summary['total_checks']} passed (score={summary['score']})")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

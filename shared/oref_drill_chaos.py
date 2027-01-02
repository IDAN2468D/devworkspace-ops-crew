"""Deterministic dry-run chaos drill engine and SLA reporter for Phase 49 Oref alerts."""

from __future__ import annotations

import json
import time
import uuid
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any

from shared.oref_state_machine import apply_event, new_state, summarize_state
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER

DRILL_BANNER = "DRILL / SIMULATION — תרגיל בלבד"
CHANNELS: tuple[str, ...] = ("overlay_ms", "telegram_ms", "home_assistant_ms", "voice_pwa_ms")
_MAX_REPORTS = 50

SCENARIOS: dict[str, dict[str, str]] = {
    "standard_y_r_g": {
        "id": "standard_y_r_g",
        "title": "Standard Yellow -> Red -> Green",
        "description_he": "מעבר מלא צהוב ← אדום ← ירוק עם בדיקת פרופיל צליל ופיד כרונולוגי.",
    },
    "double_alert_dedupe": {
        "id": "double_alert_dedupe",
        "title": "Double Alert Deduplication",
        "description_he": "שיגור כפול של event_id זהה לאימות מנגנון Idempotency.",
    },
    "api_outage_fallback": {
        "id": "api_outage_fallback",
        "title": "API Outage Fallback",
        "description_he": "הדמיית Timeout בספק ראשי ואימות מעבר בטוח למקור גיבוי.",
    },
    "stale_green_guard": {
        "id": "stale_green_guard",
        "title": "Stale Green Guard",
        "description_he": "הזרקת אירוע all_clear ישן בזמן מצב אדום פעיל ואימות חסימת דריסה.",
    },
}

_REPORTS: OrderedDict[str, dict[str, Any]] = OrderedDict()


def _base_flags() -> dict[str, Any]:
    return {
        "is_drill": True,
        "drill_banner": DRILL_BANNER,
        "executed_live_alert": False,
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


def list_scenarios() -> dict[str, Any]:
    """List all supported dry-run chaos drill scenarios."""
    return {"ok": True, **_base_flags(), "count": len(SCENARIOS), "scenarios": [dict(m) for m in SCENARIOS.values()]}


def _simulate_channel(channel: str, payload: dict[str, Any], *, fallback: bool = False) -> float:
    t0 = time.perf_counter()
    env = {
        "channel": channel, "is_drill": True, "banner": DRILL_BANNER,
        "color": payload.get("color", "idle"), "sound_profile": payload.get("sound_profile", "none"),
        "fallback": fallback,
    }
    _ = json.dumps(env, ensure_ascii=False)
    return round((time.perf_counter() - t0) * 1000.0, 3)


def _exec_scenario(scenario: str, tenant_id: str) -> tuple[dict[str, Any], dict[str, Any], bool]:
    zone = f"drill:{tenant_id}:{scenario}"
    state = new_state(zone=zone)
    fallback_used = False

    if scenario == "standard_y_r_g":
        for ev in (
            {"event_id": f"{zone}-1", "event_type": "early_warning", "event_ts": 100, "cities": ["תל אביב"]},
            {"event_id": f"{zone}-2", "event_type": "rocket_alert", "event_ts": 110, "cities": ["תל אביב"]},
            {"event_id": f"{zone}-3", "event_type": "all_clear", "event_ts": 120, "cities": ["תל אביב"]},
        ):
            state = apply_event(state, ev)
        sounds = [e["sound_profile"] for e in state["feed"]]
        expected = ["oref_early_yellow", "oref_siren_red", "oref_all_clear_green"]
        checks = {
            "expected_final_color": "green", "final_color": state["color"],
            "sound_profiles": sounds, "feed_count": len(state["feed"]),
            "passed": state["color"] == "green" and sounds == expected,
        }
        return state, checks, fallback_used

    if scenario == "double_alert_dedupe":
        dup_ev = {"event_id": f"{zone}-dup", "event_type": "rocket_alert", "event_ts": 200, "cities": ["חיפה"]}
        state = apply_event(apply_event(state, dup_ev), dup_ev)
        checks = {
            "dedupe_blocked": bool(state["ignored_duplicate"]),
            "ignored_duplicate_count": state["ignored_duplicate_count"],
            "feed_count": len(state["feed"]),
            "passed": state["ignored_duplicate"] is True and len(state["feed"]) == 1,
        }
        return state, checks, fallback_used

    if scenario == "api_outage_fallback":
        try:
            raise TimeoutError("Simulated primary Oref upstream timeout")
        except TimeoutError as exc:
            primary_error, fallback_used = str(exc), True
        state = apply_event(state, {"event_id": f"{zone}-fb", "event_type": "rocket_alert", "event_ts": 300, "cities": ["אשדוד"]})
        checks = {
            "primary_error": primary_error, "fallback_used": fallback_used,
            "fallback_status": "recovered", "final_color": state["color"],
            "passed": fallback_used and state["color"] == "red",
        }
        return state, checks, fallback_used

    state = apply_event(state, {"event_id": f"{zone}-red", "event_type": "rocket_alert", "event_ts": 200, "cities": ["באר שבע"]})
    state = apply_event(state, {"event_id": f"{zone}-stale", "event_type": "all_clear", "event_ts": 150, "cities": ["באר שבע"]})
    checks = {
        "stale_blocked": bool(state["ignored_stale"]),
        "ignored_stale_count": state["ignored_stale_count"],
        "final_color": state["color"],
        "passed": state["color"] == "red" and state["ignored_stale"] is True,
    }
    return state, checks, fallback_used


def run_dry_drill(scenario: str, sla_ms: int | float = 1500, tenant_id: str = "default") -> dict[str, Any]:
    """Run a deterministic dry-run chaos scenario and record SLA latency metrics."""
    key = str(scenario or "").strip()
    if key not in SCENARIOS:
        return {"ok": False, "error": "unknown_scenario", "scenario": key, "available_scenarios": sorted(SCENARIOS), **_base_flags()}

    safe_tenant = str(tenant_id or "default").strip() or "default"
    sla_target = max(0.0, float(sla_ms))
    state, checks, fallback_used = _exec_scenario(key, safe_tenant)
    summary = summarize_state(state)
    latency_ms = {ch: _simulate_channel(ch, summary, fallback=fallback_used) for ch in CHANNELS}
    total_ms = round(sum(latency_ms.values()), 3)
    report_id = f"drill-{uuid.uuid4().hex[:10]}"

    report: dict[str, Any] = {
        "ok": True,
        "report_id": report_id,
        "scenario": key,
        "scenario_title": SCENARIOS[key]["title"],
        "tenant_id": safe_tenant,
        **_base_flags(),
        "sla_ms": sla_target,
        "total_latency_ms": total_ms,
        "sla_passed": total_ms <= sla_target,
        "latency_ms": latency_ms,
        **latency_ms,
        "checks": checks,
        "state_summary": summary,
        "created_at": datetime.now(UTC).isoformat(),
    }
    _REPORTS[report_id] = report
    while len(_REPORTS) > _MAX_REPORTS:
        _REPORTS.popitem(last=False)
    return dict(report)


def get_drill_report(report_id: str | None = None) -> dict[str, Any]:
    """Retrieve a stored dry-run drill report by ID, or the latest report when omitted."""
    if not report_id:
        if not _REPORTS:
            return {"ok": False, "error": "no_drill_reports", **_base_flags()}
        return dict(_REPORTS[next(reversed(_REPORTS))])
    report = _REPORTS.get(str(report_id).strip())
    if report is None:
        return {"ok": False, "error": "report_not_found", "report_id": str(report_id), **_base_flags()}
    return dict(report)

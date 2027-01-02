"""Phase 47 read-only extensions for MCP Tool #90 (oref_alerts_ops): playbooks, corridor, checkin_status."""

from __future__ import annotations

import json
from typing import Any

from services.oref_alerts_service.v3_corridor import evaluate_corridor_alerts
from shared.oref_playbooks_data import get_playbook, list_playbooks
from shared.schemas_phase44_oref import OrefAlert, OrefToolResult
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, wrap_untrusted_oref

OREF_V3_READ_ACTIONS: frozenset[str] = frozenset({"playbooks", "corridor", "checkin_status"})


def run_oref_v3_read_action(
    backend: Any,
    act: str,
    *,
    city: str | None = None,
    mode_default: str = "offline_fallback",
) -> dict[str, Any]:
    """Execute read-only v3 actions with untrusted_data wrapping and safety_disclaimer."""
    if act == "playbooks":
        data = get_playbook(city) if (city and city.strip()) else list_playbooks()
        base = OrefToolResult(
            ok=True, action=act, mode=mode_default, read_only=True, executed_write=False,
            untrusted_data=wrap_untrusted_oref(json.dumps(data, ensure_ascii=False)),
            safety_disclaimer=SAFETY_DISCLAIMER,
        ).model_dump(mode="json")
        return {**base, "playbooks": data}

    if act == "corridor":
        raw_hist = backend.get_history(city=None, limit=50)
        alerts_raw = [
            a.model_dump(mode="json") if isinstance(a, OrefAlert) else dict(a)
            for a in (raw_hist.get("alerts") or [])
            if isinstance(a, (dict, OrefAlert))
        ]
        route_cities = [c.strip() for c in (city or "").split(",") if c.strip()]
        rep = evaluate_corridor_alerts(alerts_raw, route_cities=route_cities, include_airport=True).model_dump(mode="json")
        base = OrefToolResult(
            ok=True, action=act, mode=str(raw_hist.get("mode") or mode_default), read_only=True, executed_write=False,
            untrusted_data=rep["untrusted_data"], safety_disclaimer=SAFETY_DISCLAIMER,
        ).model_dump(mode="json")
        return {**base, "corridor": rep}

    # checkin_status (read-only status stub when no live check-in session query is configured)
    info = {"session_id": (city or "").strip() or None, "status": "unavailable_in_offline_mode", "counts": {"safe": 0, "in_shelter": 0, "need_help": 0, "pending": 0}}
    base = OrefToolResult(
        ok=True, action=act, mode=mode_default, read_only=True, executed_write=False,
        untrusted_data=wrap_untrusted_oref(json.dumps(info, ensure_ascii=False)),
        safety_disclaimer=SAFETY_DISCLAIMER,
    ).model_dump(mode="json")
    return {**base, "checkin": info}


__all__ = ["OREF_V3_READ_ACTIONS", "run_oref_v3_read_action"]

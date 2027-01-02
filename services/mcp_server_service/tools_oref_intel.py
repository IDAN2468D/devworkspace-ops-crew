"""Phase 48A MCP Tool #94: oref_incident_intelligence_ops (strictly read-only)."""

from __future__ import annotations

import json
import re
from typing import Any

from services.mcp_server_service.oref_intel_engine import (
    RO_TIMEOUT_SECONDS,
    build_weekly_digest,
    compute_recovery_stats,
    detect_barrage_clusters,
    load_alerts_readonly,
    recommend_safe_windows,
)
from shared.schemas_phase48a_oref import (
    DEFAULT_CLUSTER_WINDOW_SECONDS,
    MAX_INTEL_DAYS,
    MAX_INTEL_LIMIT,
    OREF_INTEL_READ_ACTIONS,
    OREF_V4_DISCLAIMER,
    OREF_V4_INVALID_INPUT,
    OREF_V4_TENANT_REQUIRED,
    OREF_V4_WINDOW_EXCEEDED,
    OrefIntelResult,
    OrefV4Error,
    wrap_untrusted_oref_v4a,
)


def _err(status_code: int, code: str, message: str, *, action: str) -> dict[str, Any]:
    return OrefIntelResult(
        ok=False, action=action, status_code=status_code, error_code=code,
        read_only=True, executed_write=False,
        untrusted_data=wrap_untrusted_oref_v4a(message),
        safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")


def _parse_int(raw: Any, field: str) -> int:
    if isinstance(raw, (bool, float)):
        raise OrefV4Error(f"Invalid {field} type.", code=OREF_V4_INVALID_INPUT, status_code=400)
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and re.fullmatch(r"[+-]?\d+", raw.strip()):
        return int(raw.strip())
    raise OrefV4Error(f"Invalid {field} value '{raw}'.", code=OREF_V4_INVALID_INPUT, status_code=400)


def oref_incident_intelligence_ops(
    action: str = "barrage_clusters",
    days: int = 7,
    limit: int = 200,
    cluster_window_seconds: int = DEFAULT_CLUSTER_WINDOW_SECONDS,
    include_drills: bool = False,
    tenant_id: str = "default",
    *,
    alerts: list[dict[str, Any]] | None = None,
    engine: Any | None = None,
) -> dict[str, Any]:
    """MCP Tool #94: Strictly read-only barrage clusters, recovery stats, safe windows, and digest."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "").strip()
    if act not in OREF_INTEL_READ_ACTIONS:
        return _err(400, OREF_V4_INVALID_INPUT, f"Unsupported action '{act}'.", action=act)
    if not tid:
        return _err(400, OREF_V4_TENANT_REQUIRED, "tenant_id is required.", action=act)
    try:
        q_days = _parse_int(days, "days")
        q_limit = _parse_int(limit, "limit")
        q_win = _parse_int(cluster_window_seconds, "cluster_window_seconds")
    except OrefV4Error as exc:
        return _err(exc.status_code, exc.code, str(exc), action=act)

    if q_days < 1 or q_days > MAX_INTEL_DAYS:
        return _err(400, OREF_V4_WINDOW_EXCEEDED, f"days must be between 1 and {MAX_INTEL_DAYS}.", action=act)
    if q_limit < 1 or q_limit > MAX_INTEL_LIMIT:
        return _err(400, OREF_V4_WINDOW_EXCEEDED, f"limit must be between 1 and {MAX_INTEL_LIMIT}.", action=act)
    if q_win < 10 or q_win > 3600:
        return _err(400, OREF_V4_INVALID_INPUT, "cluster_window_seconds must be between 10 and 3600.", action=act)

    inc_drills = bool(include_drills)
    if alerts is not None:
        source_alerts = alerts[:q_limit]
        mode, applied_limit = "injected", q_limit
    else:
        source_alerts, mode, applied_limit = load_alerts_readonly(
            days=q_days, limit=q_limit, include_drills=inc_drills,
            engine=engine, timeout_seconds=RO_TIMEOUT_SECONDS,
        )

    if act == "barrage_clusters":
        clusters = detect_barrage_clusters(source_alerts, q_win, include_drills=inc_drills)
        avg_per = round(sum(c["alert_count"] for c in clusters) / len(clusters), 2) if clusters else 0.0
        return OrefIntelResult(
            ok=True, action=act, read_only=True, executed_write=False, mode=mode,
            clusters=clusters, avg_alerts_per_barrage=avg_per, query_limit_applied=applied_limit,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(clusters, ensure_ascii=False)),
            safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if act == "recovery_stats":
        stats = compute_recovery_stats(source_alerts, include_drills=inc_drills)
        return OrefIntelResult(
            ok=True, action=act, read_only=True, executed_write=False, mode=mode,
            recovery_stats=stats, query_limit_applied=applied_limit,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(stats, ensure_ascii=False)),
            safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    if act == "safe_windows":
        windows = recommend_safe_windows(source_alerts, include_drills=inc_drills)
        return OrefIntelResult(
            ok=True, action=act, read_only=True, executed_write=False, mode=mode,
            safe_windows=windows, query_limit_applied=applied_limit,
            untrusted_data=wrap_untrusted_oref_v4a(json.dumps(windows, ensure_ascii=False)),
            safety_disclaimer=OREF_V4_DISCLAIMER,
        ).model_dump(mode="json")

    digest = build_weekly_digest(source_alerts, include_drills=inc_drills, cluster_window_seconds=q_win)
    return OrefIntelResult(
        ok=True, action=act, read_only=True, executed_write=False, mode=mode,
        clusters=detect_barrage_clusters(source_alerts, q_win, include_drills=inc_drills),
        avg_alerts_per_barrage=float(digest["avg_alerts_per_barrage"]),
        recovery_stats=digest["recovery_stats"], safe_windows=digest["safe_windows"],
        weekly_digest=digest, query_limit_applied=applied_limit,
        untrusted_data=wrap_untrusted_oref_v4a(json.dumps(digest, ensure_ascii=False)),
        safety_disclaimer=OREF_V4_DISCLAIMER,
    ).model_dump(mode="json")


__all__ = ["oref_incident_intelligence_ops"]

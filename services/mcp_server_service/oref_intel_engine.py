"""Phase 48A read-only incident intelligence engine over storage_ro."""

from __future__ import annotations

import json
import os
import statistics
import time
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from services.oref_alerts_service.storage_ro import execute_readonly_query
from shared.schemas_phase48a_oref import DEFAULT_CLUSTER_WINDOW_SECONDS, MAX_INTEL_LIMIT

RO_TIMEOUT_SECONDS, MAX_RECOVERY_PAIR_SECONDS = 5.0, 21_600.0


def _il_tz() -> timezone | ZoneInfo:
    try: return ZoneInfo("Asia/Jerusalem")  # noqa: E701
    except ZoneInfoNotFoundError: return timezone(timedelta(hours=2))  # noqa: E701


def _offline_fallback_alerts() -> list[dict[str, Any]]:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    ts = lambda h, s=0: (now - timedelta(hours=h) + timedelta(seconds=s)).isoformat()  # noqa: E731
    return [
        {"id": "fb-1", "threat_category": "rockets", "cities": ["תל אביב", "ראשון לציון"], "alert_date": ts(30, 0), "is_drill": False, "is_all_clear": False},
        {"id": "fb-2", "threat_category": "rockets", "cities": ["חולון", "בת ים"], "alert_date": ts(30, 60), "is_drill": False, "is_all_clear": False},
        {"id": "fb-3", "threat_category": "rockets", "cities": ["ראשון לציון"], "alert_date": ts(30, 120), "is_drill": False, "is_all_clear": False},
        {"id": "fb-4", "threat_category": "all_clear", "cities": ["תל אביב", "ראשון לציון", "חולון", "בת ים"], "alert_date": ts(30, 720), "is_drill": False, "is_all_clear": True},
        {"id": "fb-5", "threat_category": "uav", "cities": ["חיפה", "קריית אתא"], "alert_date": ts(14, 0), "is_drill": False, "is_all_clear": False},
        {"id": "fb-6", "threat_category": "uav", "cities": ["נשר"], "alert_date": ts(14, 90), "is_drill": False, "is_all_clear": False},
        {"id": "fb-7", "threat_category": "all_clear", "cities": ["חיפה", "קריית אתא", "נשר"], "alert_date": ts(14, 540), "is_drill": False, "is_all_clear": True},
        {"id": "fb-8", "threat_category": "rockets", "cities": ["שדרות"], "alert_date": ts(4, 0), "is_drill": False, "is_all_clear": False},
        {"id": "fb-9", "threat_category": "all_clear", "cities": ["שדרות"], "alert_date": ts(4, 480), "is_drill": False, "is_all_clear": True},
        {"id": "fb-drill", "threat_category": "rockets", "cities": ["תל אביב"], "alert_date": ts(2, 0), "is_drill": True, "is_all_clear": False},
    ]


def _parse_dt(raw: Any) -> datetime | None:
    if not raw: return None  # noqa: E701
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError: return None  # noqa: E701


def _norm_cities(alert: dict[str, Any]) -> list[str]:
    raw = alert.get("cities")
    if raw is None:
        try:
            raw = json.loads(alert.get("cities_json") or "[]") if isinstance(alert.get("cities_json"), str) else list(alert.get("cities_json") or [])
        except ValueError:
            raw = []
    return [str(c).strip() for c in raw if str(c).strip()] if isinstance(raw, (list, tuple)) else []


def _filter_alerts(alerts: list[dict[str, Any]], *, include_drills: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for a in alerts:
        if (not include_drills and bool(a.get("is_drill"))) or (dt := _parse_dt(a.get("alert_date"))) is None:
            continue
        cat = str(a.get("threat_category") or "unknown")
        out.append({**a, "_dt": dt, "_cities": _norm_cities(a), "_cat": cat, "_ac": bool(a.get("is_all_clear")) or cat == "all_clear"})
    return sorted(out, key=lambda x: x["_dt"])


def load_alerts_readonly(
    *, days: int = 7, limit: int = 200, include_drills: bool = False,
    engine: Engine | None = None, timeout_seconds: float = RO_TIMEOUT_SECONDS,
) -> tuple[list[dict[str, Any]], str, int]:
    """Read alerts strictly via storage_ro SELECT+LIMIT<=500+timeout=5s with offline fallback."""
    capped, safe_days = max(1, min(int(limit), MAX_INTEL_LIMIT)), max(1, min(int(days), 90))
    safe_timeout = max(0.05, min(float(timeout_seconds), RO_TIMEOUT_SECONDS))
    active_engine = engine
    if active_engine is None:
        db_path = os.getenv("OREF_ALERTS_DB_PATH", "/app/data/oref_alerts.db").strip()
        if db_path and Path(db_path).exists():
            try:
                active_engine = sa.create_engine(f"sqlite:///{Path(db_path).as_posix()}", future=True, connect_args={"check_same_thread": False})
            except Exception:
                active_engine = None
    if active_engine is None:
        return [a for a in _offline_fallback_alerts() if include_drills or not a.get("is_drill")][:capped], "offline_fallback", capped
    params: dict[str, Any] = {"since_ep": time.time() - safe_days * 86400.0}
    drill_clause = ""
    if not include_drills:
        drill_clause, params["drill_val"] = "AND is_drill = :drill_val", False
    sql = f"SELECT id, threat_category, cities_json, alert_date, is_drill, is_all_clear FROM oref_alert_history WHERE created_at_epoch >= :since_ep {drill_clause} ORDER BY created_at_epoch ASC LIMIT {capped}"
    try:
        rows, applied = execute_readonly_query(active_engine, sql, params, max_limit=capped, timeout_seconds=safe_timeout)
        if rows or engine is not None: return rows, "live", applied  # noqa: E701
        return [a for a in _offline_fallback_alerts() if include_drills or not a.get("is_drill")][:capped], "offline_fallback", applied
    except Exception:
        return [a for a in _offline_fallback_alerts() if include_drills or not a.get("is_drill")][:capped], "offline_fallback", capped


def detect_barrage_clusters(alerts: list[dict[str, Any]], cluster_window_seconds: int = DEFAULT_CLUSTER_WINDOW_SECONDS, *, include_drills: bool = False) -> list[dict[str, Any]]:
    """Group non-all_clear alerts separated by <= cluster_window_seconds into barrage clusters."""
    window, clusters, cur = max(10, min(int(cluster_window_seconds), 3600)), [], []
    for item in (a for a in _filter_alerts(alerts, include_drills=include_drills) if not a["_ac"]):
        if not cur or (item["_dt"] - cur[-1]["_dt"]).total_seconds() <= window: cur.append(item)  # noqa: E701
        else: clusters.append(_serialize_cluster(len(clusters) + 1, cur)); cur = [item]  # noqa: E701, E702
    if cur: clusters.append(_serialize_cluster(len(clusters) + 1, cur))  # noqa: E701
    return clusters


def _serialize_cluster(idx: int, group: list[dict[str, Any]]) -> dict[str, Any]:
    return {"cluster_id": f"barrage-{idx:03d}", "started_at": group[0]["_dt"].isoformat(), "ended_at": group[-1]["_dt"].isoformat(), "alert_count": len(group), "cities": sorted({c for g in group for c in g["_cities"]}), "categories": sorted({g["_cat"] for g in group})}


def compute_recovery_stats(alerts: list[dict[str, Any]], *, include_drills: bool = False) -> dict[str, Any]:
    """Compute duration from alert onset until matching all_clear event."""
    durations, open_dt = [], None
    for item in _filter_alerts(alerts, include_drills=include_drills):
        if not item["_ac"] and open_dt is None:
            open_dt = item["_dt"]
        elif item["_ac"] and open_dt is not None:
            delta = (item["_dt"] - open_dt).total_seconds()
            if 0 < delta <= MAX_RECOVERY_PAIR_SECONDS:
                durations.append(delta)
            open_dt = None
    if not durations:
        return {"sample_count": 0, "avg_recovery_seconds": 0.0, "min_recovery_seconds": 0.0, "max_recovery_seconds": 0.0, "median_recovery_seconds": 0.0}
    return {
        "sample_count": len(durations), "avg_recovery_seconds": round(sum(durations) / len(durations), 1),
        "min_recovery_seconds": round(min(durations), 1), "max_recovery_seconds": round(max(durations), 1),
        "median_recovery_seconds": round(float(statistics.median(durations)), 1),
    }


def recommend_safe_windows(alerts: list[dict[str, Any]], *, include_drills: bool = False) -> list[dict[str, Any]]:
    """Return quietest 2-hour local Israel windows ranked by lowest alert count."""
    tz, counts = _il_tz(), Counter()
    for item in _filter_alerts(alerts, include_drills=include_drills):
        if not item["_ac"]:
            counts[item["_dt"].astimezone(tz).hour] += 1
    windows = [{"start_hour": h, "end_hour": (h + 2) % 24, "alert_count": int(counts[h] + counts[(h + 1) % 24]), "risk_score": "low" if (counts[h] + counts[(h + 1) % 24]) == 0 else "moderate"} for h in range(0, 24, 2)]
    return sorted(windows, key=lambda w: (w["alert_count"], w["start_hour"]))[:4]


def build_weekly_digest(
    alerts: list[dict[str, Any]], *, include_drills: bool = False,
    cluster_window_seconds: int = DEFAULT_CLUSTER_WINDOW_SECONDS,
) -> dict[str, Any]:
    """Build weekly incident digest combining clusters, recovery stats, and safe windows."""
    items = [a for a in _filter_alerts(alerts, include_drills=include_drills) if not a["_ac"]]
    clusters = detect_barrage_clusters(alerts, cluster_window_seconds, include_drills=include_drills)
    avg_per = round(sum(c["alert_count"] for c in clusters) / len(clusters), 2) if clusters else 0.0
    return {
        "total_alerts": len(items), "barrage_count": len(clusters), "avg_alerts_per_barrage": avg_per,
        "top_cities": [{"city": k, "count": v} for k, v in Counter(c for a in items for c in a["_cities"]).most_common(5)],
        "by_category": dict(Counter(a["_cat"] for a in items)),
        "recovery_stats": compute_recovery_stats(alerts, include_drills=include_drills),
        "safe_windows": recommend_safe_windows(alerts, include_drills=include_drills),
    }


__all__ = ["RO_TIMEOUT_SECONDS", "build_weekly_digest", "compute_recovery_stats", "detect_barrage_clusters", "load_alerts_readonly", "recommend_safe_windows"]

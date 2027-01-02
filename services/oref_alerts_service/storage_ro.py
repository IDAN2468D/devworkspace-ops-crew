"""Read-Only DB Guard (SELECT only, enforced LIMIT <= 500, hard timeout) and stats aggregator."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from shared.schemas_phase45_oref import (
    OREF_DB_READONLY_VIOLATION,
    OREF_DB_TIMEOUT,
    SAFETY_DISCLAIMER,
    OrefAlertError,
    OrefStatsResponse,
)

MAX_RO_LIMIT = 500
_LIMIT_RE = re.compile(r"\bLIMIT\s+(\d+)\b", re.IGNORECASE)
_FORBIDDEN_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|REPLACE|ATTACH|DETACH|PRAGMA|GRANT|REVOKE|COPY)\b",
    re.IGNORECASE,
)


def validate_readonly_select(sql: str, *, max_limit: int = MAX_RO_LIMIT) -> tuple[str, int]:
    """Allow single SELECT statements only, enforce LIMIT <= max_limit, block mutations."""
    cap = max(1, min(int(max_limit), MAX_RO_LIMIT))
    cleaned = (sql or "").strip()
    if not cleaned:
        raise OrefAlertError(f"{OREF_DB_READONLY_VIOLATION}: empty query.", code=OREF_DB_READONLY_VIOLATION, status_code=403)
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if ";" in cleaned:
        raise OrefAlertError(
            f"{OREF_DB_READONLY_VIOLATION}: multi-statement SQL is forbidden.",
            code=OREF_DB_READONLY_VIOLATION,
            status_code=403,
        )
    if not cleaned.upper().startswith("SELECT"):
        raise OrefAlertError(
            f"{OREF_DB_READONLY_VIOLATION}: only SELECT queries are allowed.",
            code=OREF_DB_READONLY_VIOLATION,
            status_code=403,
        )
    if _FORBIDDEN_RE.search(cleaned):
        raise OrefAlertError(
            f"{OREF_DB_READONLY_VIOLATION}: forbidden SQL keyword detected.",
            code=OREF_DB_READONLY_VIOLATION,
            status_code=403,
        )
    match = _LIMIT_RE.search(cleaned)
    if match:
        requested = int(match.group(1))
        applied = min(max(1, requested), cap)
        if requested > cap:
            cleaned = _LIMIT_RE.sub(f"LIMIT {applied}", cleaned, count=1)
    else:
        applied = cap
        cleaned = f"{cleaned} LIMIT {applied}"
    return cleaned, applied


def execute_readonly_query(
    engine: Engine,
    sql: str,
    params: dict[str, Any] | None = None,
    *,
    max_limit: int = MAX_RO_LIMIT,
    timeout_seconds: float = 5.0,
) -> tuple[list[dict[str, Any]], int]:
    """Execute a validated SELECT query under strict LIMIT and timeout enforcement."""
    safe_sql, applied_limit = validate_readonly_select(sql, max_limit=max_limit)
    bounded_timeout = max(0.05, min(float(timeout_seconds), 15.0))
    deadline = time.monotonic() + bounded_timeout
    dialect = engine.dialect.name
    try:
        with engine.connect() as conn:
            if dialect == "sqlite":
                raw_conn = conn.connection.driver_connection
                if raw_conn is not None and hasattr(raw_conn, "set_progress_handler"):
                    raw_conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
                try:
                    rows = conn.execute(text(safe_sql), params or {}).mappings().all()
                finally:
                    if raw_conn is not None and hasattr(raw_conn, "set_progress_handler"):
                        raw_conn.set_progress_handler(None, 0)
            else:
                ms = max(50, int(bounded_timeout * 1000))
                conn.execute(text(f"SET LOCAL statement_timeout = {ms}"))
                rows = conn.execute(text(safe_sql), params or {}).mappings().all()
            if time.monotonic() > deadline:
                raise TimeoutError("Read-only query exceeded timeout")
            return [dict(r) for r in rows], applied_limit
    except (OperationalError, TimeoutError) as exc:
        msg = str(exc).lower()
        if isinstance(exc, TimeoutError) or "interrupted" in msg or "timeout" in msg or "cancel" in msg:
            raise OrefAlertError(
                f"{OREF_DB_TIMEOUT}: read-only query exceeded {bounded_timeout}s.",
                code=OREF_DB_TIMEOUT,
                status_code=504,
            ) from exc
        raise


def _il_tz() -> timezone | ZoneInfo:
    try:
        return ZoneInfo("Asia/Jerusalem")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=2))


def compute_stats_from_rows(
    current_rows: list[dict[str, Any]],
    prev_count: int,
    *,
    window_days: int,
    query_limit_applied: int,
) -> OrefStatsResponse:
    """Aggregate peak hours (IL), top cities, categories, and weekly delta with sliding-window dedup."""
    il_tz = _il_tz()
    hour_counts: Counter[int] = Counter()
    city_counts: Counter[str] = Counter()
    cat_counts: Counter[str] = Counter()
    seen_waves: set[tuple[str, str, bool]] = set()
    seen_city_waves: set[tuple[str, str, str, bool]] = set()
    total = 0
    for row in current_rows:
        cat = str(row.get("threat_category") or "unknown")
        raw_dt = str(row.get("alert_date") or "")
        local_dt: datetime | None = None
        try:
            dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
            dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
            local_dt = dt.astimezone(il_tz)
        except ValueError:
            pass
        is_drill = bool(row.get("is_drill"))
        minute_key = local_dt.strftime("%Y-%m-%d %H:%M") if local_dt else raw_dt[:16]
        wave_key = (cat, minute_key, is_drill)
        is_new_wave = wave_key not in seen_waves
        if is_new_wave:
            seen_waves.add(wave_key)
            cat_counts[cat] += 1
        if cat == "all_clear":
            continue
        if is_new_wave:
            total += 1
            if local_dt is not None:
                hour_counts[local_dt.hour] += 1
        raw_cities = row.get("cities_json") or "[]"
        try:
            cities = json.loads(raw_cities) if isinstance(raw_cities, str) else list(raw_cities)
        except ValueError:
            cities = []
        for city in cities:
            name = city.strip() if isinstance(city, str) else ""
            if name and (name, cat, minute_key, is_drill) not in seen_city_waves:
                seen_city_waves.add((name, cat, minute_key, is_drill))
                city_counts[name] += 1
    delta_pct = round(((total - prev_count) / prev_count) * 100.0, 1) if prev_count > 0 else 0.0
    quietest = sorted(({"hour": h, "count": int(hour_counts.get(h, 0))} for h in range(24)), key=lambda x: (x["count"], x["hour"]))[:5]
    return OrefStatsResponse(
        ok=True, window_days=window_days, total_alerts=total, previous_window_alerts=prev_count,
        weekly_delta_pct=delta_pct, peak_hours=[{"hour": h, "count": c} for h, c in hour_counts.most_common(5)],
        quietest_hours=quietest,
        top_cities=[{"city": city, "count": c} for city, c in city_counts.most_common(10)],
        by_category=dict(cat_counts), chart_png_base64=None, read_only=True,
        query_limit_applied=query_limit_applied, safety_disclaimer=SAFETY_DISCLAIMER,
    )

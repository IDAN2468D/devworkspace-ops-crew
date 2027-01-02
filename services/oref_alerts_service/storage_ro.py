"""Read-Only DB Guard (SELECT only, enforced LIMIT <= 500, hard timeout) and stats aggregator."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import UTC, datetime
from typing import Any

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


def compute_stats_from_rows(
    current_rows: list[dict[str, Any]],
    prev_count: int,
    *,
    window_days: int,
    query_limit_applied: int,
) -> OrefStatsResponse:
    """Aggregate peak hours, top cities, category breakdown, and weekly delta from history rows."""
    hour_counts: Counter[int] = Counter()
    city_counts: Counter[str] = Counter()
    cat_counts: Counter[str] = Counter()
    for row in current_rows:
        cat_counts[str(row.get("threat_category") or "unknown")] += 1
        raw_dt = str(row.get("alert_date") or "")
        try:
            dt = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
            hour_counts[dt.astimezone(UTC).hour] += 1
        except ValueError:
            pass
        raw_cities = row.get("cities_json") or "[]"
        try:
            cities = json.loads(raw_cities) if isinstance(raw_cities, str) else list(raw_cities)
        except ValueError:
            cities = []
        for city in cities:
            if isinstance(city, str) and city.strip():
                city_counts[city.strip()] += 1
    total = len(current_rows)
    if prev_count > 0:
        delta_pct = round(((total - prev_count) / prev_count) * 100.0, 1)
    else:
        delta_pct = 100.0 if total > 0 else 0.0
    return OrefStatsResponse(
        ok=True,
        window_days=window_days,
        total_alerts=total,
        previous_window_alerts=prev_count,
        weekly_delta_pct=delta_pct,
        peak_hours=[{"hour": h, "count": c} for h, c in hour_counts.most_common(5)],
        top_cities=[{"city": city, "count": c} for city, c in city_counts.most_common(10)],
        by_category=dict(cat_counts),
        chart_png_base64=None,
        read_only=True,
        query_limit_applied=query_limit_applied,
        safety_disclaimer=SAFETY_DISCLAIMER,
    )

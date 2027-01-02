"""Dual SQLite/PostgreSQL storage (SQLAlchemy 2.0) for subscriptions, alert history, and profiles."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from services.oref_alerts_service.storage_ro import (
    MAX_RO_LIMIT,
    compute_stats_from_rows,
    execute_readonly_query,
)
from shared.schemas_phase45_oref import (
    OrefAlertV2,
    OrefStatsResponse,
    QuietHoursConfig,
    SubscriptionProfile,
)

logger = logging.getLogger(__name__)


def _build_metadata() -> tuple[sa.MetaData, sa.Table, sa.Table, sa.Table]:
    meta = sa.MetaData()
    subs = sa.Table("subscriptions", meta, sa.Column("city", sa.String(128), primary_key=True), sa.Column("created_at", sa.Text, nullable=False))
    hist = sa.Table(
        "oref_alert_history", meta,
        sa.Column("id", sa.String(128), primary_key=True), sa.Column("cat", sa.String(16), nullable=False),
        sa.Column("threat_category", sa.String(48), nullable=False), sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("title", sa.String(256), nullable=False), sa.Column("desc", sa.Text, nullable=False),
        sa.Column("cities_json", sa.Text, nullable=False), sa.Column("migun_seconds", sa.Integer, nullable=True),
        sa.Column("alert_date", sa.String(64), nullable=False), sa.Column("created_at_epoch", sa.Float, nullable=False),
        sa.Column("is_drill", sa.Boolean, nullable=False, default=False), sa.Column("is_all_clear", sa.Boolean, nullable=False, default=False),
        sa.Column("source", sa.String(32), nullable=False), sa.Column("untrusted_data", sa.Text, nullable=False),
    )
    profs = sa.Table(
        "subscription_profiles", meta,
        sa.Column("profile_id", sa.String(64), primary_key=True), sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("chat_id", sa.String(64), nullable=False), sa.Column("name", sa.String(64), nullable=False),
        sa.Column("cities_json", sa.Text, nullable=False), sa.Column("quiet_hours_json", sa.Text, nullable=False),
        sa.Column("quiet_override_json", sa.Text, nullable=False), sa.Column("priority", sa.String(16), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, default=True), sa.Column("updated_at", sa.String(64), nullable=False),
    )
    return meta, subs, hist, profs


def resolve_database_url(state_db_path: str, database_url: str = "") -> str:
    if database_url and database_url.strip(): return database_url.strip()  # noqa: E701
    if state_db_path == ":memory:": return "sqlite:///:memory:"  # noqa: E701
    try: Path(state_db_path).parent.mkdir(parents=True, exist_ok=True)  # noqa: E701
    except OSError as exc:
        logger.warning("SQLite dir unwritable (%s); falling back to :memory:", exc); return "sqlite:///:memory:"  # noqa: E702
    return f"sqlite:///{Path(state_db_path).as_posix()}"


def _make_engine(url: str) -> tuple[Engine, str]:
    backend = "postgresql" if url.startswith("postgresql") else "sqlite"
    kwargs: dict[str, Any] = {"future": True}
    if url == "sqlite:///:memory:": kwargs.update({"connect_args": {"check_same_thread": False}, "poolclass": StaticPool})  # noqa: E701
    elif backend == "sqlite": kwargs["connect_args"] = {"check_same_thread": False}  # noqa: E701
    return sa.create_engine(url, **kwargs), backend


class OrefStorage:
    """Idempotent dual SQLite/PostgreSQL persistence layer with Read-Only stats guard."""

    def __init__(self, *, state_db_path: str = "/app/data/oref_alerts.db", database_url: str = "") -> None:
        self.database_url = resolve_database_url(state_db_path, database_url)
        self.engine, self.backend = _make_engine(self.database_url)
        self._meta, self._subs, self._hist, self._profs = _build_metadata()
        self._ready = False
        self._init_schema()

    def _init_schema(self) -> None:
        try: self._meta.create_all(self.engine); self._ready = True  # noqa: E701, E702
        except Exception as exc:
            if self.backend == "sqlite" and self.database_url != "sqlite:///:memory:":
                logger.warning("SQLite init failed (%s); falling back to :memory:", exc)
                self.database_url = "sqlite:///:memory:"
                self.engine, self.backend = _make_engine(self.database_url)
                self._meta.create_all(self.engine); self._ready = True  # noqa: E702
            else:
                logger.warning("OrefStorage init skipped (%s); running degraded without persistence", exc)

    def load_subscriptions(self) -> list[str]:
        if not self._ready:
            return []
        try:
            with self.engine.connect() as conn:
                return [str(r[0]) for r in conn.execute(sa.select(self._subs.c.city).order_by(self._subs.c.city)).all()]
        except Exception as exc:
            logger.warning("Failed loading subscriptions: %s", exc)
            return []

    def save_subscriptions(self, cities: list[str]) -> None:
        if not self._ready:
            return
        now = datetime.now(UTC).isoformat()
        try:
            with self.engine.begin() as conn:
                conn.execute(sa.delete(self._subs))
                if cities:
                    conn.execute(sa.insert(self._subs), [{"city": c, "created_at": now} for c in cities])
        except Exception as exc:
            logger.warning("Failed saving subscriptions: %s", exc)

    def record_alert(self, alert: OrefAlertV2) -> None:
        if not self._ready:
            return
        row = {
            "id": alert.id, "cat": alert.cat, "threat_category": alert.threat_category, "severity": alert.severity,
            "title": alert.title, "desc": alert.desc, "cities_json": json.dumps(alert.cities, ensure_ascii=False),
            "migun_seconds": alert.migun_seconds, "alert_date": alert.alert_date, "created_at_epoch": time.time(),
            "is_drill": bool(alert.is_drill), "is_all_clear": bool(alert.is_all_clear),
            "source": alert.source, "untrusted_data": alert.untrusted_data,
        }
        try:
            with self.engine.begin() as conn:
                conn.execute(sa.delete(self._hist).where(self._hist.c.id == alert.id))
                conn.execute(sa.insert(self._hist), row)
        except Exception as exc:
            logger.warning("Failed recording alert history %s: %s", alert.id, exc)

    def _row_to_profile(self, row: dict[str, Any]) -> SubscriptionProfile:
        return SubscriptionProfile(
            profile_id=str(row["profile_id"]), tenant_id=str(row["tenant_id"]), chat_id=str(row["chat_id"]),
            name=str(row["name"]), cities=json.loads(row["cities_json"]),
            quiet_hours=QuietHoursConfig.model_validate(json.loads(row["quiet_hours_json"])),
            quiet_override_categories=json.loads(row["quiet_override_json"]),
            priority=row["priority"], enabled=bool(row["enabled"]), updated_at=str(row["updated_at"]),
        )

    def upsert_profile(self, profile: SubscriptionProfile) -> SubscriptionProfile:
        updated = profile.model_copy(update={"updated_at": datetime.now(UTC).isoformat()})
        if not self._ready:
            return updated
        data = {
            "profile_id": updated.profile_id, "tenant_id": updated.tenant_id, "chat_id": updated.chat_id,
            "name": updated.name, "cities_json": json.dumps(updated.cities, ensure_ascii=False),
            "quiet_hours_json": json.dumps(updated.quiet_hours.model_dump(mode="json")),
            "quiet_override_json": json.dumps(list(updated.quiet_override_categories)),
            "priority": updated.priority, "enabled": updated.enabled, "updated_at": updated.updated_at,
        }
        with self.engine.begin() as conn:
            conn.execute(sa.delete(self._profs).where(self._profs.c.profile_id == updated.profile_id))
            conn.execute(sa.insert(self._profs), data)
        return updated

    def get_profile(self, tenant_id: str, profile_id: str) -> SubscriptionProfile | None:
        if not self._ready:
            return None
        stmt = sa.select(self._profs).where(self._profs.c.profile_id == profile_id, self._profs.c.tenant_id == tenant_id)
        with self.engine.connect() as conn:
            row = conn.execute(stmt).mappings().first()
            return self._row_to_profile(dict(row)) if row else None

    def list_profiles(self, tenant_id: str, chat_id: str | None = None) -> list[SubscriptionProfile]:
        if not self._ready:
            return []
        stmt = sa.select(self._profs).where(self._profs.c.tenant_id == tenant_id)
        if chat_id:
            stmt = stmt.where(self._profs.c.chat_id == chat_id)
        with self.engine.connect() as conn:
            return [self._row_to_profile(dict(r)) for r in conn.execute(stmt.order_by(self._profs.c.name)).mappings().all()]

    def delete_profile(self, tenant_id: str, profile_id: str) -> bool:
        if not self._ready:
            return False
        stmt = sa.delete(self._profs).where(self._profs.c.profile_id == profile_id, self._profs.c.tenant_id == tenant_id)
        with self.engine.begin() as conn:
            return bool(conn.execute(stmt).rowcount)

    def query_stats(self, *, window_days: int = 7, include_drills: bool = False, timeout_seconds: float = 5.0) -> OrefStatsResponse:
        if not self._ready:
            return compute_stats_from_rows([], 0, window_days=window_days, query_limit_applied=MAX_RO_LIMIT)
        days = max(1, min(int(window_days), 90))
        now_ep = time.time()
        cur_start, prev_start = now_ep - days * 86400.0, now_ep - 2 * days * 86400.0
        drill_clause = "" if include_drills else "AND is_drill = :drill_val"
        cur_params: dict[str, Any] = {"cur_start": cur_start}
        prev_params: dict[str, Any] = {"prev_start": prev_start, "cur_start": cur_start}
        if not include_drills:
            cur_params["drill_val"] = False
            prev_params["drill_val"] = False
        cur_sql = f"SELECT threat_category, alert_date, cities_json, is_drill FROM oref_alert_history WHERE created_at_epoch >= :cur_start {drill_clause} ORDER BY created_at_epoch DESC"
        prev_sql = f"SELECT COUNT(*) AS cnt FROM oref_alert_history WHERE created_at_epoch >= :prev_start AND created_at_epoch < :cur_start AND threat_category != 'all_clear' {drill_clause}"
        cur_rows, applied = execute_readonly_query(self.engine, cur_sql, cur_params, timeout_seconds=timeout_seconds)
        prev_rows, _ = execute_readonly_query(self.engine, prev_sql, prev_params, timeout_seconds=timeout_seconds)
        return compute_stats_from_rows(cur_rows, int((prev_rows[0]["cnt"] if prev_rows else 0) or 0), window_days=days, query_limit_applied=applied)

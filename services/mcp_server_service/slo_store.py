"""Phase 46 tenant-isolated local SQLite store for SLOs, incidents, timelines, and postmortems."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from services.mcp_server_service.slo_evidence_guard import redact_slo_text
from shared.schemas_phase46_slo import (
    MAX_EVENTS,
    SLO_NOT_FOUND,
    ActionItemDraft,
    IncidentTimelineEvent,
    PostmortemDraft,
    SLOPostmortemError,
    wrap_untrusted_evidence,
)

DEFAULT_SLO_DB_PATH = "data/slo_postmortem.sqlite3"
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS slos (tenant_id TEXT NOT NULL, service TEXT NOT NULL, slo_target_pct REAL NOT NULL,
    error_ratio_5m REAL NOT NULL, error_ratio_1h REAL NOT NULL, error_ratio_30m REAL NOT NULL,
    error_ratio_6h REAL NOT NULL, error_ratio_30d REAL NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant_id, service));
CREATE TABLE IF NOT EXISTS incidents (tenant_id TEXT NOT NULL, incident_id TEXT NOT NULL, service TEXT NOT NULL,
    title TEXT NOT NULL, severity TEXT NOT NULL, status TEXT NOT NULL, root_cause_hypothesis TEXT NOT NULL,
    started_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (tenant_id, incident_id));
CREATE TABLE IF NOT EXISTS timeline_events (event_id TEXT NOT NULL, tenant_id TEXT NOT NULL, incident_id TEXT NOT NULL,
    ts TEXT NOT NULL, kind TEXT NOT NULL, actor TEXT NOT NULL, summary TEXT NOT NULL,
    untrusted_data TEXT NOT NULL, masked_entities TEXT NOT NULL, PRIMARY KEY (tenant_id, event_id));
CREATE TABLE IF NOT EXISTS action_items (action_item_id TEXT NOT NULL, tenant_id TEXT NOT NULL, incident_id TEXT NOT NULL,
    title TEXT NOT NULL, owner TEXT NOT NULL, priority TEXT NOT NULL, due_days INTEGER NOT NULL,
    status TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (tenant_id, action_item_id));
CREATE TABLE IF NOT EXISTS postmortems (postmortem_id TEXT NOT NULL, tenant_id TEXT NOT NULL, incident_id TEXT NOT NULL,
    payload_json TEXT NOT NULL, generated_at TEXT NOT NULL, PRIMARY KEY (tenant_id, postmortem_id));
"""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _resolve_db_path(explicit_path: str | None) -> str:
    raw = (explicit_path or os.getenv("SLO_POSTMORTEM_DB_PATH") or DEFAULT_SLO_DB_PATH).strip()
    if raw == ":memory:":
        return ":memory:"
    target = Path(raw)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        return str(target)
    except OSError:
        return ":memory:"


class SLOPostmortemStore:
    """Thread-safe local SQLite repository enforcing strict tenant_id isolation."""

    def __init__(self, db_path: str | None = None, *, seed: bool = True) -> None:
        self._lock = threading.RLock()
        self.db_path = _resolve_db_path(db_path)
        try:
            self._open(self.db_path)
        except (OSError, sqlite3.OperationalError):
            self.db_path = ":memory:"
            self._open(":memory:")
        if seed:
            self.seed_defaults()

    def _open(self, path: str) -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA_SQL)
        self._conn.commit()

    def seed_defaults(self, tenant_id: str = "default") -> None:
        """Idempotently seed deterministic SLO and incident fixtures for local/CI use."""
        ts = _now()
        with self._lock:
            if self._conn.execute("SELECT COUNT(*) FROM slos WHERE tenant_id = ?", (tenant_id,)).fetchone()[0]:
                return
            slos = [
                (tenant_id, "api-gateway", 99.9, 0.018, 0.016, 0.009, 0.007, 0.00045, ts),
                (tenant_id, "ops-agent", 99.9, 0.004, 0.005, 0.0075, 0.0068, 0.00025, ts),
                (tenant_id, "search-service", 99.95, 0.0002, 0.0003, 0.0002, 0.0002, 0.00005, ts),
            ]
            self._conn.executemany("INSERT OR REPLACE INTO slos VALUES (?,?,?,?,?,?,?,?,?)", slos)
            self.create_incident(tenant_id, "inc-101", "api-gateway", "Elevated 5xx error rate on api-gateway", "sev1", "Upstream connection pool saturation following burst traffic.")
            self.add_timeline_event(tenant_id, "inc-101", "Fast burn alert fired (1h/5m >= 14.4x).", kind="alert", actor="alertmanager")
            self.add_timeline_event(tenant_id, "inc-101", "On-call SRE acknowledged and began read-only triage.", kind="triage", actor="sre-oncall")
            self.add_action_item(tenant_id, "inc-101", "Tune api-gateway upstream connection pool limits", owner="platform-sre", priority="high", due_days=3)

    def reset(self, *, seed: bool = True) -> None:
        with self._lock:
            for tbl in ("slos", "incidents", "timeline_events", "action_items", "postmortems"):
                self._conn.execute(f"DELETE FROM {tbl}")
            self._conn.commit()
        if seed:
            self.seed_defaults()

    def upsert_slo(self, tenant_id: str, service: str, *, slo_target_pct: float = 99.9, error_ratio_5m: float = 0.0, error_ratio_1h: float = 0.0, error_ratio_30m: float = 0.0, error_ratio_6h: float = 0.0, error_ratio_30d: float = 0.0) -> None:
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO slos VALUES (?,?,?,?,?,?,?,?,?)", (tenant_id, service, slo_target_pct, error_ratio_5m, error_ratio_1h, error_ratio_30m, error_ratio_6h, error_ratio_30d, _now()))
            self._conn.commit()

    def list_slos(self, tenant_id: str, *, service: str = "") -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM slos WHERE tenant_id = ? AND service = ?" if service else "SELECT * FROM slos WHERE tenant_id = ? ORDER BY service"
            rows = self._conn.execute(sql, (tenant_id, service) if service else (tenant_id,)).fetchall()
        return [dict(r) for r in rows]

    def create_incident(self, tenant_id: str, incident_id: str, service: str, title: str, severity: str = "sev2", root_cause_hypothesis: str = "Pending human SRE investigation.", status: str = "open") -> dict[str, Any]:
        clean_title, _ = redact_slo_text(title)
        clean_hyp, _ = redact_slo_text(root_cause_hypothesis)
        ts = _now()
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO incidents VALUES (?,?,?,?,?,?,?,?,?)", (tenant_id, incident_id, service, clean_title, severity, status, clean_hyp, ts, ts))
            self._conn.commit()
        return self.get_incident(tenant_id, incident_id)

    def get_incident(self, tenant_id: str, incident_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM incidents WHERE tenant_id = ? AND incident_id = ?", (tenant_id, incident_id)).fetchone()
        if row is None:
            raise SLOPostmortemError(f"{SLO_NOT_FOUND}: incident '{incident_id}' not found for tenant.", code=SLO_NOT_FOUND, status_code=404)
        return dict(row)

    def list_incidents(self, tenant_id: str, *, service: str = "") -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM incidents WHERE tenant_id = ? AND service = ? ORDER BY started_at DESC" if service else "SELECT * FROM incidents WHERE tenant_id = ? ORDER BY started_at DESC"
            rows = self._conn.execute(sql, (tenant_id, service) if service else (tenant_id,)).fetchall()
        return [dict(r) for r in rows]

    def add_timeline_event(self, tenant_id: str, incident_id: str, summary: str, *, kind: str = "note", actor: str = "system", ts: str | None = None, event_id: str | None = None) -> IncidentTimelineEvent:
        clean_summary, masked = redact_slo_text(summary)
        eid, event_ts, wrapped = event_id or f"ev-{uuid4().hex[:10]}", ts or _now(), wrap_untrusted_evidence(clean_summary)
        with self._lock:
            self._conn.execute("INSERT INTO timeline_events VALUES (?,?,?,?,?,?,?,?,?)", (eid, tenant_id, incident_id, event_ts, kind, actor, clean_summary, wrapped, json.dumps(masked)))
            self._conn.commit()
        return IncidentTimelineEvent(event_id=eid, incident_id=incident_id, tenant_id=tenant_id, ts=event_ts, kind=kind, actor=actor, summary=clean_summary, untrusted_data=wrapped, masked_entities=masked)

    def list_timeline_events(self, tenant_id: str, incident_id: str, *, limit: int = MAX_EVENTS) -> list[IncidentTimelineEvent]:
        self.get_incident(tenant_id, incident_id)
        capped = max(1, min(int(limit), MAX_EVENTS))
        with self._lock:
            rows = self._conn.execute("SELECT * FROM timeline_events WHERE tenant_id = ? AND incident_id = ? ORDER BY ts ASC, rowid ASC LIMIT ?", (tenant_id, incident_id, capped)).fetchall()
        return [IncidentTimelineEvent(event_id=r["event_id"], incident_id=r["incident_id"], tenant_id=r["tenant_id"], ts=r["ts"], kind=r["kind"], actor=r["actor"], summary=r["summary"], untrusted_data=r["untrusted_data"], masked_entities=json.loads(r["masked_entities"] or "[]")) for r in rows]

    def add_action_item(self, tenant_id: str, incident_id: str, title: str, *, owner: str = "sre-oncall", priority: str = "medium", due_days: int = 7, status: str = "proposed") -> ActionItemDraft:
        clean_title, _ = redact_slo_text(title)
        aid, ts = f"ai-{uuid4().hex[:10]}", _now()
        with self._lock:
            self._conn.execute("INSERT INTO action_items VALUES (?,?,?,?,?,?,?,?,?)", (aid, tenant_id, incident_id, clean_title, owner, priority, due_days, status, ts))
            self._conn.commit()
        return ActionItemDraft(action_item_id=aid, incident_id=incident_id, tenant_id=tenant_id, title=clean_title, owner=owner, priority=priority, due_days=due_days, status=status, created_at=ts)

    def list_action_items(self, tenant_id: str, incident_id: str) -> list[ActionItemDraft]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM action_items WHERE tenant_id = ? AND incident_id = ? ORDER BY created_at ASC", (tenant_id, incident_id)).fetchall()
        return [ActionItemDraft(**dict(r)) for r in rows]

    def save_postmortem(self, draft: PostmortemDraft) -> None:
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO postmortems VALUES (?,?,?,?,?)", (draft.postmortem_id, draft.tenant_id, draft.incident_id, draft.model_dump_json(), draft.generated_at or _now()))
            self._conn.commit()


__all__ = ["DEFAULT_SLO_DB_PATH", "SLOPostmortemStore"]

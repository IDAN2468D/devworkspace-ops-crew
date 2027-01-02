"""Phase 48A tenant-isolated SQLite store for emergency kit items and shelter reports."""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from shared.schemas_phase48a_oref import (
    OREF_V4_INVALID_INPUT,
    OREF_V4_TENANT_REQUIRED,
    OrefV4Error,
    mask_pii_text,
    mask_user_id,
    utc_now_iso,
)

DEFAULT_OREF_READINESS_DB_PATH = "oref_readiness.db"
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS kit_items (
    tenant_id TEXT NOT NULL, item_id TEXT NOT NULL, name TEXT NOT NULL,
    category TEXT NOT NULL, quantity INTEGER NOT NULL, expires_on TEXT,
    notes TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (tenant_id, item_id)
);
CREATE TABLE IF NOT EXISTS shelter_reports (
    tenant_id TEXT NOT NULL, report_id TEXT NOT NULL, shelter_id TEXT NOT NULL,
    status TEXT NOT NULL, note TEXT NOT NULL, reporter_masked TEXT NOT NULL,
    created_at TEXT NOT NULL, PRIMARY KEY (tenant_id, report_id)
);
"""


def _require_tenant(tenant_id: str | None) -> str:
    tid = (tenant_id or "").strip()
    if not tid:
        raise OrefV4Error("tenant_id is required.", code=OREF_V4_TENANT_REQUIRED, status_code=400)
    return tid


def _parse_date(raw: date | str | None) -> date | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise OrefV4Error(f"Invalid ISO date '{raw}'.", code=OREF_V4_INVALID_INPUT, status_code=400) from exc


def _resolve_db_path(explicit_path: str | None) -> str:
    raw = (explicit_path or os.getenv("OREF_READINESS_DB_PATH") or DEFAULT_OREF_READINESS_DB_PATH).strip()
    if raw == ":memory:":
        return ":memory:"
    target = Path(raw)
    try:
        if str(target.parent) not in ("", "."): target.parent.mkdir(parents=True, exist_ok=True)  # noqa: E701
        return str(target)
    except (PermissionError, OSError): return ":memory:"  # noqa: E701


class OrefReadinessStore:
    """Thread-safe SQLite store enforcing strict tenant_id isolation."""

    def __init__(self, db_path: str | None = None, *, seed: bool = True) -> None:
        self._lock = threading.RLock()
        self.db_path = _resolve_db_path(db_path)
        try: self._open(self.db_path)  # noqa: E701
        except (PermissionError, OSError, sqlite3.OperationalError):
            self.db_path = ":memory:"; self._open(":memory:")  # noqa: E702
        if seed: self.seed_defaults()  # noqa: E701

    def _open(self, path: str) -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA_SQL)
        self._conn.commit()

    def seed_defaults(self, tenant_id: str = "default") -> None:
        """Idempotently seed baseline kit items for the default tenant only."""
        tid = _require_tenant(tenant_id)
        with self._lock:
            if self._conn.execute("SELECT COUNT(*) FROM kit_items WHERE tenant_id = ?", (tid,)).fetchone()[0]:
                return
        today = datetime.now(UTC).date()
        samples = [
            ("kit-water", "מים מינרליים (שישיות)", "water", 4, (today + timedelta(days=25)).isoformat()),
            ("kit-food", "שימורים ומזון יבש", "food", 6, (today + timedelta(days=120)).isoformat()),
            ("kit-meds", "ערכת עזרה ראשונה", "medical", 1, (today + timedelta(days=10)).isoformat()),
            ("kit-bat", "סוללות לפנס ורדיו", "power", 8, (today + timedelta(days=2)).isoformat()),
            ("kit-radio", "רדיו חירום ידני", "comms", 1, None),
        ]
        for iid, name, cat, qty, exp in samples:
            self.upsert_item(tid, name, item_id=iid, category=cat, quantity=qty, expires_on=exp)

    def reset(self, *, seed: bool = True) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM kit_items")
            self._conn.execute("DELETE FROM shelter_reports")
            self._conn.commit()
        if seed:
            self.seed_defaults()

    def upsert_item(
        self, tenant_id: str, name: str, *, category: str = "general",
        quantity: int = 1, expires_on: str | None = None, notes: str = "", item_id: str | None = None,
    ) -> dict[str, Any]:
        tid, clean_name = _require_tenant(tenant_id), (name or "").strip()[:128]
        if not clean_name:
            raise OrefV4Error("Item name is required.", code=OREF_V4_INVALID_INPUT, status_code=400)
        parsed_exp = _parse_date(expires_on)
        exp_str = parsed_exp.isoformat() if parsed_exp else None
        iid, qty, cat = (item_id or f"kit-{uuid4().hex[:8]}").strip(), max(0, int(quantity)), (category or "general").strip()[:64]
        safe_notes, ts = mask_pii_text(notes)[:256], utc_now_iso()
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO kit_items VALUES (?,?,?,?,?,?,?,?)", (tid, iid, clean_name, cat, qty, exp_str, safe_notes, ts))
            self._conn.commit()
        return {"tenant_id": tid, "item_id": iid, "name": clean_name, "category": cat, "quantity": qty, "expires_on": exp_str, "notes": safe_notes, "updated_at": ts}

    def list_items(self, tenant_id: str) -> list[dict[str, Any]]:
        tid = _require_tenant(tenant_id)
        with self._lock:
            rows = self._conn.execute("SELECT * FROM kit_items WHERE tenant_id = ? ORDER BY COALESCE(expires_on, '9999-12-31'), name", (tid,)).fetchall()
        return [dict(r) for r in rows]

    def get_expiring(self, tenant_id: str, as_of: date | str | None = None) -> dict[str, Any]:
        tid, ref = _require_tenant(tenant_id), _parse_date(as_of) or datetime.now(UTC).date()
        items = self.list_items(tid)
        urgent_3d, soon_14d, upcoming_30d, penalty = [], [], [], 0
        for item in items:
            if int(item["quantity"]) <= 0:
                penalty += 15
            exp = _parse_date(item.get("expires_on"))
            if exp is None:
                continue
            days_left = (exp - ref).days
            entry = {**item, "days_left": days_left}
            if days_left <= 3:
                urgent_3d.append(entry); penalty += 25 if days_left < 0 else 18  # noqa: E702
            elif days_left <= 14:
                soon_14d.append(entry); penalty += 10  # noqa: E702
            elif days_left <= 30:
                upcoming_30d.append(entry); penalty += 4  # noqa: E702
        base = 0 if not items else min(100, 60 + len(items) * 8)
        return {"as_of": ref.isoformat(), "urgent_3d": urgent_3d, "soon_14d": soon_14d, "upcoming_30d": upcoming_30d, "readiness_score": max(0, min(100, base - penalty))}

    def add_shelter_report(
        self, tenant_id: str, shelter_id: str, *, status: str = "operational",
        note: str = "", reporter: str = "", report_id: str | None = None,
    ) -> dict[str, Any]:
        tid, sid = _require_tenant(tenant_id), (shelter_id or "").strip()[:128]
        if not sid:
            raise OrefV4Error("shelter_id is required.", code=OREF_V4_INVALID_INPUT, status_code=400)
        rid, st = (report_id or f"shr-{uuid4().hex[:8]}").strip(), (status or "operational").strip()[:64]
        safe_note, reporter_masked, ts = mask_pii_text(note)[:256], mask_user_id(reporter) if reporter else "", utc_now_iso()
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO shelter_reports VALUES (?,?,?,?,?,?,?)", (tid, rid, sid, st, safe_note, reporter_masked, ts))
            self._conn.commit()
        return {"tenant_id": tid, "report_id": rid, "shelter_id": sid, "status": st, "note": safe_note, "reporter_masked": reporter_masked, "created_at": ts}

    def list_shelter_reports(self, tenant_id: str, *, shelter_id: str = "") -> list[dict[str, Any]]:
        tid, sid = _require_tenant(tenant_id), (shelter_id or "").strip()
        sql, params = ("SELECT * FROM shelter_reports WHERE tenant_id = ? AND shelter_id = ? ORDER BY created_at DESC", (tid, sid)) if sid else ("SELECT * FROM shelter_reports WHERE tenant_id = ? ORDER BY created_at DESC", (tid,))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


__all__ = ["DEFAULT_OREF_READINESS_DB_PATH", "OrefReadinessStore"]

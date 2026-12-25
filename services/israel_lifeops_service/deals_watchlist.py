"""Tenant-isolated SQLite price-drop watchlist for Israel Deals Hunter (Phase 32)."""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from shared.schemas_deals_il import PriceWatchCreateRequest, PriceWatchRecord, is_allowed_deal_url

DEFAULT_DEALS_DB_PATH = "data/israel_deals_watchlist.db"
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS price_watches (
    watch_id TEXT PRIMARY KEY, query TEXT NOT NULL, target_ils REAL NOT NULL,
    tenant_id TEXT NOT NULL, chat_id TEXT NOT NULL DEFAULT '', include_global INTEGER NOT NULL DEFAULT 1,
    last_best_ils REAL, last_store TEXT, last_url TEXT,
    active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_price_watches_tenant ON price_watches(tenant_id, active);
"""
_COLS = (
    "watch_id, query, target_ils, tenant_id, chat_id, include_global, "
    "last_best_ils, last_store, last_url, active, created_at, updated_at"
)


def _to_record(r: sqlite3.Row) -> PriceWatchRecord:
    return PriceWatchRecord(
        watch_id=r["watch_id"], query=r["query"], target_ils=float(r["target_ils"]),
        tenant_id=r["tenant_id"], chat_id=r["chat_id"], include_global=bool(r["include_global"]),
        last_best_ils=float(r["last_best_ils"]) if r["last_best_ils"] is not None else None,
        last_store=r["last_store"], last_url=r["last_url"], active=bool(r["active"]),
        created_at=r["created_at"], updated_at=r["updated_at"],
    )


class DealsWatchlistStore:
    """Thread-safe SQLite watchlist with automatic schema init and strict tenant isolation."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._explicit_path = str(db_path) if db_path is not None else None
        self._lock = threading.Lock()
        self._mem_conn: sqlite3.Connection | None = None
        if self._explicit_path == ":memory:":
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(_SCHEMA_SQL)
            conn.commit()
            self._mem_conn = conn

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._mem_conn is not None:
            yield self._mem_conn
            return
        raw = self._explicit_path or os.getenv("IL_DEALS_DB_PATH") or DEFAULT_DEALS_DB_PATH
        Path(raw).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(raw, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA_SQL)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def add_watch(self, req: PriceWatchCreateRequest) -> PriceWatchRecord:
        """Create and persist a price watch strictly scoped to req.tenant_id."""
        now = datetime.now(UTC).isoformat()
        rec = PriceWatchRecord(
            watch_id=f"watch-{uuid4().hex[:12]}", query=req.query.strip(), target_ils=round(req.target_ils, 2),
            tenant_id=(req.tenant_id or "default").strip(), chat_id=(req.chat_id or "").strip(),
            include_global=bool(req.include_global), active=True, created_at=now, updated_at=now,
        )
        with self._lock, self._connect() as conn:
            conn.execute(
                f"INSERT INTO price_watches ({_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rec.watch_id, rec.query, rec.target_ils, rec.tenant_id, rec.chat_id,
                 int(rec.include_global), None, None, None, 1, rec.created_at, rec.updated_at),
            )
            conn.commit()
        return rec

    def list_watches(self, tenant_id: str = "default", *, active_only: bool = True) -> list[PriceWatchRecord]:
        """List watches belonging strictly to tenant_id."""
        tenant = (tenant_id or "default").strip()
        extra = " AND active = 1" if active_only else ""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_COLS} FROM price_watches WHERE tenant_id = ?{extra} ORDER BY created_at DESC",
                (tenant,),
            ).fetchall()
        return [_to_record(r) for r in rows]

    def remove_watch(self, watch_id: str, tenant_id: str = "default") -> bool:
        """Delete a watch only if it belongs to tenant_id."""
        tenant = (tenant_id or "default").strip()
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM price_watches WHERE watch_id = ? AND tenant_id = ?", (watch_id, tenant))
            conn.commit()
            return cur.rowcount > 0

    def update_watch_price(
        self, watch_id: str, tenant_id: str, best_ils: float, store: str, url: str
    ) -> PriceWatchRecord | None:
        """Update observed best offer within tenant_id (strict URL allowlist)."""
        if url and not is_allowed_deal_url(url):
            raise ValueError("Refusing to store non-allowlisted URL on price watch.")
        tenant, now = (tenant_id or "default").strip(), datetime.now(UTC).isoformat()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE price_watches SET last_best_ils=?, last_store=?, last_url=?, updated_at=? "
                "WHERE watch_id=? AND tenant_id=?",
                (round(float(best_ils), 2), store[:64], url or None, now, watch_id, tenant),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                f"SELECT {_COLS} FROM price_watches WHERE watch_id = ? AND tenant_id = ?",
                (watch_id, tenant),
            ).fetchone()
        return _to_record(row) if row else None

    def list_all_active_watches(self) -> list[PriceWatchRecord]:
        """Return all active watches across tenants for the scheduled price-drop job."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(f"SELECT {_COLS} FROM price_watches WHERE active = 1 ORDER BY created_at ASC").fetchall()
        return [_to_record(r) for r in rows]


DEFAULT_WATCHLIST_STORE = DealsWatchlistStore()
add_watch = DEFAULT_WATCHLIST_STORE.add_watch
list_watches = DEFAULT_WATCHLIST_STORE.list_watches
remove_watch = DEFAULT_WATCHLIST_STORE.remove_watch
update_watch_price = DEFAULT_WATCHLIST_STORE.update_watch_price
list_all_active_watches = DEFAULT_WATCHLIST_STORE.list_all_active_watches

"""Read-only TLV flight deal radar, door-to-door ILS cost, watchlist & packing (Phase 35B)."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from services.israel_lifeops_service.config import wrap_untrusted_data
from shared.schemas_phase35_travel import (
    ALLOWED_BOOKING_HOSTS,
    TLVFlightOffer,
    TLVPackingListResponse,
    TLVRouteWatch,
    TLVSearchResponse,
    TravelSeason,
)

logger = logging.getLogger(__name__)
DEFAULT_TRAVEL_DB_PATH = "data/israel_travel_watchlist.db"
_SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS tlv_route_watches ("
    "watch_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, origin TEXT NOT NULL DEFAULT 'TLV', "
    "destination TEXT NOT NULL, target_ils REAL NOT NULL, last_seen_ils REAL, "
    "price_drop_alert INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);"
    "CREATE INDEX IF NOT EXISTS idx_tlv_watches_tenant ON tlv_route_watches(tenant_id, destination);"
)
_FALLBACK_FARES_USD: dict[str, tuple[float, float]] = {
    "ATH": (180.0, 45.0), "LCA": (120.0, 35.0), "FCO": (240.0, 50.0), "LON": (310.0, 60.0),
    "LHR": (310.0, 60.0), "PAR": (290.0, 55.0), "BUD": (175.0, 45.0), "PRG": (210.0, 45.0), "NYC": (720.0, 80.0),
}
_CARRIERS = (
    ("El Al", "https://www.elal.com/flights"),
    ("Israir", "https://www.israir.co.il/flights"),
    ("Arkia", "https://www.arkia.co.il/flights"),
)
_SEASON_PACKING: dict[TravelSeason, tuple[list[str], list[str]]] = {
    "winter": (["warm coat", "thermal layers", "waterproof shoes", "scarf & gloves", "umbrella"],
               ["מעיל חם", "שכבות תרמיות", "נעליים עמידות למים", "צעיף וכפפות", "מטרייה"]),
    "summer": (["light shirts", "sunscreen", "sunglasses", "hat", "swimwear"],
               ["חולצות קלילות", "קרם הגנה", "משקפי שמש", "כובע", "בגד ים"]),
    "spring": (["light jacket", "walking shoes", "layered tops", "daypack"],
               ["ז׳קט קל", "נעלי הליכה נוחות", "שכבות ביגוד", "תיק יום"]),
    "autumn": (["windbreaker", "jeans", "umbrella", "long-sleeve shirts"],
               ["מעיל רוח", "מכנסי ג׳ינס", "מטרייה", "חולצות ארוכות"]),
}


def _norm_tenant(tenant_id: str | None) -> str:
    return (tenant_id or "default").strip() or "default"


def _sanitize_url(url: str) -> str:
    p = urlparse((url or "").strip())
    return url.strip() if p.scheme == "https" and (p.hostname or "").lower() in ALLOWED_BOOKING_HOSTS else "https://www.skyscanner.co.il/transport/flights"


def compute_total_ils(base_usd: float, baggage_usd: float = 0.0, fx_rate: float = 3.70) -> float:
    """Compute true door-to-door ILS cost (fare + baggage) * FX rate."""
    return round((max(float(base_usd), 0.0) + max(float(baggage_usd), 0.0)) * float(fx_rate), 2)


class TLVTravelWatchStore:
    """Thread-safe SQLite watchlist scoped strictly by tenant_id."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._explicit_path = str(db_path) if db_path is not None else None
        self._lock, self._mem_conn = threading.Lock(), None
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
        raw = self._explicit_path or os.getenv("IL_TRAVEL_DB_PATH") or DEFAULT_TRAVEL_DB_PATH
        Path(raw).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(raw, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA_SQL)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def add_watch(self, destination: str, target_ils: float, tenant_id: str = "default", origin: str = "TLV") -> TLVRouteWatch:
        tenant, dest, orig = _norm_tenant(tenant_id), destination.strip().upper(), (origin or "TLV").strip().upper()
        w = TLVRouteWatch(watch_id=f"trv-{uuid4().hex[:12]}", tenant_id=tenant, origin=orig,
                          destination=dest, target_ils=round(float(target_ils), 2), created_at=datetime.now(UTC).isoformat())
        with self._lock, self._connect() as conn:
            conn.execute("INSERT INTO tlv_route_watches (watch_id, tenant_id, origin, destination, target_ils, "
                         "last_seen_ils, price_drop_alert, created_at) VALUES (?, ?, ?, ?, ?, NULL, 0, ?)",
                         (w.watch_id, tenant, orig, dest, w.target_ils, w.created_at))
            conn.commit()
        return w

    def list_watches(self, tenant_id: str = "default") -> list[TLVRouteWatch]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT watch_id, tenant_id, origin, destination, target_ils, last_seen_ils, price_drop_alert, "
                "created_at FROM tlv_route_watches WHERE tenant_id = ? ORDER BY created_at DESC", (_norm_tenant(tenant_id),),
            ).fetchall()
        return [
            TLVRouteWatch(watch_id=r["watch_id"], tenant_id=r["tenant_id"], origin=r["origin"],
                          destination=r["destination"], target_ils=float(r["target_ils"]),
                          last_seen_ils=float(r["last_seen_ils"]) if r["last_seen_ils"] is not None else None,
                          price_drop_alert=bool(r["price_drop_alert"]), created_at=r["created_at"])
            for r in rows
        ]

    def remove_watch(self, watch_id: str, tenant_id: str = "default") -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM tlv_route_watches WHERE watch_id = ? AND tenant_id = ?", (watch_id, _norm_tenant(tenant_id)))
            conn.commit()
            return cur.rowcount > 0

    def flag_price_drops(self, destination: str, observed_ils: float, tenant_id: str = "default") -> bool:
        tenant, dest, triggered = _norm_tenant(tenant_id), destination.strip().upper(), False
        with self._lock, self._connect() as conn:
            for row in conn.execute("SELECT watch_id, target_ils FROM tlv_route_watches WHERE tenant_id = ? AND destination = ?", (tenant, dest)).fetchall():
                drop = observed_ils <= float(row["target_ils"])
                triggered = triggered or drop
                conn.execute("UPDATE tlv_route_watches SET last_seen_ils=?, price_drop_alert=? WHERE watch_id=? AND tenant_id=?",
                             (round(observed_ils, 2), int(drop), row["watch_id"], tenant))
            conn.commit()
        return triggered


DEFAULT_TRAVEL_STORE = TLVTravelWatchStore()


def search_tlv_deals(
    destination: str, base_usd: float = 0.0, baggage_usd: float = 0.0, fx_rate: float = 3.70,
    origin: str = "TLV", target_ils: float | None = None, tenant_id: str = "default",
    store: TLVTravelWatchStore | None = None,
) -> TLVSearchResponse:
    """Compare read-only TLV deals with true door-to-door ILS pricing (auto_booking=False)."""
    dest, orig, tenant = destination.strip().upper(), (origin or "TLV").strip().upper(), _norm_tenant(tenant_id)
    if base_usd <= 0:
        base_usd, default_bag = _FALLBACK_FARES_USD.get(dest, (260.0, 50.0))
        baggage_usd = baggage_usd if baggage_usd > 0 else default_bag
    total_ils = compute_total_ils(base_usd, baggage_usd, fx_rate)
    drop = (store or DEFAULT_TRAVEL_STORE).flag_price_drops(dest, total_ils, tenant_id=tenant) or (
        target_ils is not None and total_ils <= target_ils
    )
    offers = [
        TLVFlightOffer(origin=orig, destination=dest, airline=carrier, base_usd=round(base_usd + i * 12.0, 2),
                       baggage_usd=round(baggage_usd, 2), fx_rate=round(fx_rate, 4),
                       total_ils=compute_total_ils(base_usd + i * 12.0, baggage_usd, fx_rate),
                       booking_url=_sanitize_url(f"{url}/{orig.lower()}/{dest.lower()}"),
                       below_target=drop and i == 0, tenant_id=tenant)
        for i, (carrier, url) in enumerate(_CARRIERS)
    ]
    wrapped = wrap_untrusted_data(f"{orig}->{dest} base=${base_usd:.2f} bag=${baggage_usd:.2f} total={total_ils:.2f}", "tlv_travel")
    logger.debug("TLV radar snapshot %s tenant=%s", wrapped[:120], tenant)
    summary_he = f"טיסות {orig}->{dest}: עלות מלאה ₪{total_ils:.2f} (קריאה בלבד, ללא הזמנה אוטומטית)" + (" | התראת ירידת מחיר!" if drop else "")
    return TLVSearchResponse(origin=orig, destination=dest, tenant_id=tenant, base_usd=round(base_usd, 2),
                             baggage_usd=round(baggage_usd, 2), fx_rate=round(fx_rate, 4), total_ils=total_ils,
                             offers=offers, price_drop_alert=drop, untrusted_source="tlv_travel",
                             summary_he=summary_he, read_only=True, auto_booking=False)


def build_packing_checklist(destination: str, days: int = 4, season: TravelSeason = "summer", tenant_id: str = "default") -> TLVPackingListResponse:
    """Build deterministic packing checklist by destination, duration, and season."""
    s_en, s_he = _SEASON_PACKING.get(season, _SEASON_PACKING["summer"])
    qty = min(max(int(days), 1), 14)
    return TLVPackingListResponse(
        destination=destination.strip(), days=days, season=season, tenant_id=_norm_tenant(tenant_id),
        items=["passport & boarding pass", "travel insurance PDF", f"{qty}x socks & underwear", "charger", *s_en],
        items_he=["דרכון וכרטיס טיסה", "ביטוח נסיעות (PDF)", f"{qty}x גרביים והלבשה תחתונה", "מטען ומתאם", *s_he],
        read_only=True, auto_booking=False,
    )


add_route_watch, list_watches, remove_watch = (
    DEFAULT_TRAVEL_STORE.add_watch, DEFAULT_TRAVEL_STORE.list_watches, DEFAULT_TRAVEL_STORE.remove_watch,
)

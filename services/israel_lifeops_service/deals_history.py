"""Tenant-isolated 30-day price history, fake-discount scoring & in-memory PNG chart."""

from __future__ import annotations

import base64
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from shared.schemas_deals_il import is_allowed_deal_url
from shared.schemas_deals_v2 import PriceHistoryPoint, PriceHistorySummary, PriceVerdict

DEFAULT_HISTORY_DB_PATH = "data/israel_deals_watchlist.db"
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS deals_price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, query_norm TEXT NOT NULL, query TEXT NOT NULL,
    tenant_id TEXT NOT NULL, store TEXT NOT NULL, domain TEXT NOT NULL, url TEXT NOT NULL,
    total_ils REAL NOT NULL, captured_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deals_history_lookup ON deals_price_history(tenant_id, query_norm, captured_at);
"""


def _parse_iso(ts: str) -> datetime:
    cleaned = (ts or "").replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def render_price_history_png(summary: PriceHistorySummary) -> bytes:
    """Render a sleek dark-theme PNG price trend chart strictly in memory (zero temp files)."""
    w, h = 800, 420
    img = Image.new("RGB", (w, h), (15, 23, 42))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((20, 20, w - 20, h - 20), radius=16, fill=(30, 41, 59), outline=(51, 65, 85), width=2)
    title_q = summary.query.encode("ascii", errors="ignore").decode("ascii").strip() or "Product"
    draw.text((44, 38), f"30-Day Price History: {title_q[:42]}", fill=(248, 250, 252))
    badge_color = {"historic_low": (34, 197, 94), "good_deal": (56, 189, 248), "inflated": (244, 63, 94)}.get(
        summary.verdict, (148, 163, 184)
    )
    draw.text((44, 62), f"Verdict: {summary.verdict.upper()} ({summary.pct_vs_avg:+.1f}% vs avg)", fill=badge_color)

    px0, py0, px1, py1 = 80, 100, w - 50, h - 75
    draw.rectangle((px0, py0, px1, py1), fill=(15, 23, 42), outline=(71, 85, 105), width=1)
    prices = [p.total_ils for p in summary.points]
    if summary.current_best_ils is not None and (not prices or prices[-1] != summary.current_best_ils):
        prices.append(summary.current_best_ils)
    if not prices:
        draw.text((px0 + 210, (py0 + py1) // 2), "No price snapshots yet", fill=(148, 163, 184))
    else:
        lo, hi = min(prices), max(prices)
        span = max(hi - lo, max(lo * 0.1, 10.0))
        y_min, y_max = max(0.0, lo - span * 0.15), hi + span * 0.15

        def y_of(val: float) -> int:
            return int(py1 - ((val - y_min) / max(y_max - y_min, 1.0)) * (py1 - py0))
        for frac in (0.0, 0.5, 1.0):
            gy = int(py0 + frac * (py1 - py0))
            gval = y_max - frac * (y_max - y_min)
            draw.line((px0, gy, px1, gy), fill=(30, 41, 59), width=1)
            draw.text((30, gy - 6), f"{gval:.0f}", fill=(148, 163, 184))
        if summary.avg_30d_ils is not None:
            ay = y_of(summary.avg_30d_ils)
            for dx in range(px0, px1, 16):
                draw.line((dx, ay, min(dx + 9, px1), ay), fill=(245, 158, 11), width=2)
            draw.text((px1 - 95, max(py0 + 4, ay - 16)), f"Avg {summary.avg_30d_ils:.0f}", fill=(245, 158, 11))
        n = len(prices)
        pts = [(px0 + 20 if n == 1 else int(px0 + 20 + i * (px1 - px0 - 40) / (n - 1)), y_of(v)) for i, v in enumerate(prices)]
        if len(pts) >= 2:
            draw.line(pts, fill=(56, 189, 248), width=3)
        min_idx = prices.index(min(prices))
        for i, (x, y) in enumerate(pts):
            col = (34, 197, 94) if i == min_idx else (244, 63, 94) if i == n - 1 and summary.verdict == "inflated" else (56, 189, 248)
            r = 6 if i in (min_idx, n - 1) else 4
            draw.ellipse((x - r, y - r, x + r, y + r), fill=col, outline=(255, 255, 255))
        draw.text((px0, py1 + 14), f"Min: {summary.min_30d_ils or lo:.0f} ILS   Avg: {summary.avg_30d_ils or lo:.0f} ILS   Max: {summary.max_30d_ils or hi:.0f} ILS   Now: {prices[-1]:.0f} ILS", fill=(203, 213, 225))

    draw.text((44, h - 42), "DevWorkspace Israel Deals Hunter v2 (Read-Only)", fill=(100, 116, 139))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class DealsHistoryStore:
    """Thread-safe SQLite store for tenant-isolated deal price snapshots."""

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
        raw = self._explicit_path or os.getenv("IL_DEALS_DB_PATH") or DEFAULT_HISTORY_DB_PATH
        Path(raw).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(raw, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA_SQL)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def record_price_snapshot(
        self, query: str, store: str, domain: str, url: str, total_ils: float, *,
        tenant_id: str = "default", captured_at: str | None = None,
    ) -> PriceHistoryPoint:
        """Persist a verified allowlisted price snapshot scoped to tenant_id."""
        if not is_allowed_deal_url(url):
            raise ValueError("Refusing to record non-allowlisted URL in price history.")
        q, tenant = query.strip(), (tenant_id or "default").strip()
        ts = captured_at or datetime.now(UTC).isoformat()
        point = PriceHistoryPoint(captured_at=ts, store=store[:64], domain=domain[:120], url=url, total_ils=round(float(total_ils), 2))
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO deals_price_history (query_norm, query, tenant_id, store, domain, url, total_ils, captured_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (q.lower(), q[:160], tenant, point.store, point.domain, point.url, point.total_ils, point.captured_at),
            )
            conn.commit()
        return point

    def get_price_history(
        self, query: str, *, tenant_id: str = "default", days: int = 30,
        current_best_ils: float | None = None, include_chart: bool = False,
    ) -> PriceHistorySummary:
        """Compute 30-day min/max/avg, fake-discount verdict, and optional in-memory PNG chart."""
        q, tenant, win = query.strip(), (tenant_id or "default").strip(), max(1, min(int(days), 365))
        cutoff = datetime.now(UTC) - timedelta(days=win)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT captured_at, store, domain, url, total_ils FROM deals_price_history "
                "WHERE tenant_id = ? AND query_norm = ? ORDER BY captured_at ASC",
                (tenant, q.lower()),
            ).fetchall()
        points = [
            PriceHistoryPoint(captured_at=r["captured_at"], store=r["store"], domain=r["domain"], url=r["url"], total_ils=float(r["total_ils"]))
            for r in rows if _parse_iso(r["captured_at"]) >= cutoff
        ]
        prices = [p.total_ils for p in points]
        if not prices and current_best_ils is None:
            summary = PriceHistorySummary(query=q, tenant_id=tenant, days=win, verdict="normal", verdict_note_he="אין עדיין היסטוריית מחירים למוצר זה")
        else:
            cur = round(float(current_best_ils), 2) if current_best_ils is not None else prices[-1]
            baseline = prices if (prices and current_best_ils is not None) else (prices or [cur])
            all_vals = prices + ([cur] if current_best_ils is not None else [])
            avg_v, min_v, max_v = round(sum(baseline) / len(baseline), 2), round(min(all_vals), 2), round(max(all_vals), 2)
            pct = round(((cur - avg_v) / avg_v) * 100.0, 1) if avg_v > 0 else 0.0
            verdict: PriceVerdict
            if (cur <= min_v and pct <= -3.0) or pct <= -10.0:
                verdict, note = "historic_low", f"שפל היסטורי! זול ב-{abs(pct):.1f}% מהממוצע ({win} ימים)"
            elif pct <= -5.0:
                verdict, note = "good_deal", f"מחיר טוב — זול ב-{abs(pct):.1f}% מהממוצע"
            elif pct > 10.0:
                verdict, note = "inflated", f"זהירות: המחיר גבוה ב-{pct:.1f}% מהממוצע (חשש למבצע לא אמיתי)"
            else:
                verdict, note = "normal", f"מחיר רגיל סביב הממוצע של {win} הימים האחרונים"
            summary = PriceHistorySummary(
                query=q, tenant_id=tenant, days=win, points=points, current_best_ils=cur,
                min_30d_ils=min_v, max_30d_ils=max_v, avg_30d_ils=avg_v, pct_vs_avg=pct,
                verdict=verdict, verdict_note_he=note,
            )
        if include_chart:
            summary.chart_png_base64 = base64.b64encode(render_price_history_png(summary)).decode("ascii")
        return summary


DEFAULT_HISTORY_STORE = DealsHistoryStore()
record_price_snapshot = DEFAULT_HISTORY_STORE.record_price_snapshot
get_price_history = DEFAULT_HISTORY_STORE.get_price_history

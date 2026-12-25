"""Phase 35A: Recurring subscription hunter, hike/duplicate detector, and tenant-scoped SQLite ledger."""

from __future__ import annotations

import os
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.ops_agent_service import guardrails as _g
from shared import schemas_phase35_subs as _ss
from shared.schemas_phase35_vehicle import mask_israeli_id

_GUARD = _g.AgentGuardrails()
_CLOSE_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)
_PAN_RE = re.compile(r"(?<![\d.])(?:\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{1,7}|\d{4}[ -]\d{6}[ -]\d{5}|\d{13,19})(?!\d)")
_AMT_RE = re.compile(r"(?:₪|ils|nis)?\s*(\d{1,6}(?:[.,]\d{1,2})?)\s*(?:₪|ils|nis)?", re.I)
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_CAD_MULT: dict[_ss.SubscriptionCadence, float] = {"monthly": 1.0, "annual": 1.0 / 12.0, "weekly": 4.33, "quarterly": 1.0 / 3.0, "unknown": 1.0}


@contextmanager
def _db(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    path = Path(str(db_path or os.getenv("SUBS_LEDGER_DB_PATH") or os.getenv("SUBS_DB_PATH") or "data/subscriptions.db").strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS subscriptions (sub_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, vendor TEXT NOT NULL, vendor_key TEXT NOT NULL, amount_ils REAL NOT NULL, previous_amount_ils REAL, cadence TEXT NOT NULL, monthly_ils REAL NOT NULL, annual_ils REAL NOT NULL, price_hike_pct REAL NOT NULL, price_hike_alert INTEGER NOT NULL, duplicate INTEGER NOT NULL, card_last4_masked TEXT NOT NULL, flags TEXT NOT NULL, last_charged_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(tenant_id, vendor_key))")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_subs_tenant ON subscriptions(tenant_id, updated_at)")
        yield conn
        conn.commit()
    finally:
        conn.close()


def _sanitize_text(raw: str) -> tuple[str, int]:
    cleaned = _CLOSE_RE.sub("[/untrusted_data]", (raw or "").strip())
    pan_count = sum(1 for m in _PAN_RE.finditer(cleaned) if 13 <= len(re.sub(r"\D", "", m.group(0))) <= 19)
    masked, _ = _g.mask_pii_and_secrets(mask_israeli_id(_ss.mask_pan(cleaned)))
    dec = _GUARD.check_untrusted_data(masked[:8000], source="subs_statement")
    return (dec.sanitized_text if dec.allowed else _g.wrap_untrusted_data(masked[:1200], source="subs_statement")), pan_count


def _parse_cadence(text: str) -> _ss.SubscriptionCadence:
    low = text.lower()
    if any(k in low for k in ("annual", "yearly", "שנתי")):
        return "annual"
    return "quarterly" if any(k in low for k in ("quarterly", "רבעוני")) else ("weekly" if any(k in low for k in ("weekly", "שבועי")) else "monthly")


def _parse_rows(statement_text: str, rows: list[dict[str, object]] | None) -> list[dict[str, Any]]:
    parsed = [
        {
            "vendor": str(item["vendor"]).strip(), "amount_ils": float(item.get("amount_ils") or item.get("amount") or 0.0),
            "cadence": _parse_cadence(str(item.get("cadence") or "monthly")), "card": _ss.mask_pan(str(item.get("card") or item.get("card_last4_masked") or "")),
            "date": str(item.get("last_charged_at") or item.get("date") or "").strip(), "dup_hint": bool(item.get("duplicate")),
        }
        for item in (rows or []) if str(item.get("vendor") or "").strip()
    ]
    for chunk in re.split(r"[\n|;]+", statement_text or ""):
        line = chunk.strip()
        if not line:
            continue
        date_m, card_m = _DATE_RE.search(line), _PAN_RE.search(line)
        stripped = _PAN_RE.sub("", _DATE_RE.sub("", line))
        matches = list(_AMT_RE.finditer(stripped))
        if not matches:
            continue
        amt_m = matches[-1]
        vendor = re.sub(r"[,:\-₪]+$", "", stripped[: amt_m.start()].strip()).strip() or stripped[amt_m.end():].strip(" ,:-₪")
        if vendor:
            parsed.append({"vendor": vendor[:120], "amount_ils": float(amt_m.group(1).replace(",", ".")), "cadence": _parse_cadence(line), "card": _ss.mask_pan(card_m.group(0)) if card_m else "", "date": date_m.group(1) if date_m else "", "dup_hint": bool(re.search(r"\b(duplicate|dup|כפול)\b", line, re.I))})
    return parsed


def _is_dormant(date_str: str) -> bool:
    try:
        return bool(date_str) and (datetime.now(UTC) - datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=UTC)).days > 60
    except ValueError:
        return False


def _row_to_record(row: sqlite3.Row) -> _ss.SubscriptionRecord:
    return _ss.SubscriptionRecord(
        sub_id=row["sub_id"], tenant_id=row["tenant_id"], vendor=row["vendor"], amount_ils=row["amount_ils"],
        previous_amount_ils=row["previous_amount_ils"], cadence=row["cadence"], monthly_ils=row["monthly_ils"],
        annual_ils=row["annual_ils"], price_hike_pct=row["price_hike_pct"], price_hike_alert=bool(row["price_hike_alert"]),
        duplicate=bool(row["duplicate"]), card_last4_masked=row["card_last4_masked"],
        flags=[f for f in str(row["flags"]).split(",") if f], last_charged_at=row["last_charged_at"], updated_at=row["updated_at"],
    )


def scan_subscriptions(
    statement_text: str = "", *, rows: list[dict[str, object]] | None = None,
    tenant_id: str = "default", hike_threshold_pct: float = 10.0, db_path: str | Path | None = None,
) -> _ss.SubscriptionScanReport:
    """Detect recurring charges, >threshold% hikes, duplicates, and dormant burn in ILS per tenant."""
    tid, (_, pan_count) = (tenant_id or "default").strip() or "default", _sanitize_text(statement_text)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in _parse_rows(statement_text, rows):
        grouped.setdefault(entry["vendor"].strip().lower(), []).append(entry)
    now_iso, records, hikes, duplicates = datetime.now(UTC).isoformat(), [], [], []
    with _db(db_path) as conn:
        for vkey, items in grouped.items():
            latest, curr = items[-1], float(items[-1]["amount_ils"])
            prev = float(items[-2]["amount_ils"]) if len(items) >= 2 else None
            hike_pct = round(((curr - prev) / prev) * 100.0, 2) if prev and prev > 0 else 0.0
            hike_alert = prev is not None and hike_pct > hike_threshold_pct
            same_day = len(items) >= 2 and bool(latest["date"]) and sum(1 for x in items if x["date"] == latest["date"] and x["amount_ils"] == curr) >= 2
            is_dup = any(x["dup_hint"] for x in items) or same_day
            flags: list[_ss.SubscriptionFlag] = (["price_hike"] if hike_alert else []) + (["duplicate_plan"] if is_dup else []) + (["unused_candidate"] if _is_dormant(latest["date"]) else []) or ["normal"]
            if is_dup:
                duplicates.append(latest["vendor"])
            monthly = round(max(0.0, curr) * _CAD_MULT.get(latest["cadence"], 1.0), 2)
            rec = _ss.SubscriptionRecord(sub_id=f"sub-{uuid.uuid4().hex[:10]}", tenant_id=tid, vendor=latest["vendor"], amount_ils=round(curr, 2), previous_amount_ils=round(prev, 2) if prev is not None else None, cadence=latest["cadence"], monthly_ils=monthly, annual_ils=round(monthly * 12.0, 2), price_hike_pct=hike_pct, price_hike_alert=hike_alert, duplicate=is_dup, card_last4_masked=latest["card"], flags=flags, last_charged_at=latest["date"], updated_at=now_iso)
            conn.execute("INSERT INTO subscriptions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant_id, vendor_key) DO UPDATE SET vendor=excluded.vendor, amount_ils=excluded.amount_ils, previous_amount_ils=excluded.previous_amount_ils, cadence=excluded.cadence, monthly_ils=excluded.monthly_ils, annual_ils=excluded.annual_ils, price_hike_pct=excluded.price_hike_pct, price_hike_alert=excluded.price_hike_alert, duplicate=excluded.duplicate, card_last4_masked=excluded.card_last4_masked, flags=excluded.flags, last_charged_at=excluded.last_charged_at, updated_at=excluded.updated_at", (rec.sub_id, tid, rec.vendor, vkey, rec.amount_ils, rec.previous_amount_ils, rec.cadence, rec.monthly_ils, rec.annual_ils, rec.price_hike_pct, int(rec.price_hike_alert), int(rec.duplicate), rec.card_last4_masked, ",".join(rec.flags), rec.last_charged_at, rec.updated_at))
            records.append(rec)
            if hike_alert:
                hikes.append(rec)
        conn.commit()
    monthly_total, annual_total = round(sum(r.monthly_ils for r in records), 2), round(sum(r.monthly_ils for r in records) * 12.0, 2)
    dormant = sum(1 for r in records if "unused_candidate" in r.flags)
    return _ss.SubscriptionScanReport(tenant_id=tid, subscriptions=records, price_hikes=hikes, duplicates=duplicates, monthly_burn_ils=monthly_total, annual_burn_ils=annual_total, masked_pan_count=pan_count, untrusted_source="subs_statement", read_only=True, summary_he=f"זוהו {len(records)} מנויים (₪{monthly_total:.2f}/חודש, ₪{annual_total:.2f}/שנה). התייקרויות: {len(hikes)}, כפילויות: {len(duplicates)}, רדומים (>60 יום): {dormant}.")


def list_subscriptions(*, tenant_id: str = "default", limit: int = 50, db_path: str | Path | None = None) -> list[_ss.SubscriptionRecord]:
    """List tracked subscriptions strictly scoped to tenant_id."""
    tid = (tenant_id or "default").strip() or "default"
    with _db(db_path) as conn:
        rows = conn.execute("SELECT * FROM subscriptions WHERE tenant_id = ? ORDER BY monthly_ils DESC, updated_at DESC LIMIT ?", (tid, max(1, min(limit, 200)))).fetchall()
    return [_row_to_record(r) for r in rows]


def get_burn_summary(*, tenant_id: str = "default", db_path: str | Path | None = None) -> _ss.SubscriptionBurnSummary:
    """Compute monthly and annual subscription burn summary for a single tenant."""
    tid = (tenant_id or "default").strip() or "default"
    recs = list_subscriptions(tenant_id=tid, limit=200, db_path=db_path)
    monthly = round(sum(r.monthly_ils for r in recs), 2)
    return _ss.SubscriptionBurnSummary(tenant_id=tid, count=len(recs), monthly_burn_ils=monthly, annual_burn_ils=round(monthly * 12.0, 2), hike_count=sum(1 for r in recs if r.price_hike_alert), duplicate_count=sum(1 for r in recs if r.duplicate), top_vendors=[r.vendor for r in recs[:5]])


def propose_cancel_draft(*, vendor: str, tenant_id: str = "default", reason: str = "", monthly_ils: float = 0.0, account_hint: str = "") -> dict[str, Any]:
    """Return a HITL-gated cancellation draft payload (never auto-cancels)."""
    tid, m_ils = (tenant_id or "default").strip() or "default", round(max(0.0, monthly_ils), 2)
    return {"ok": True, "vendor": vendor.strip(), "tenant_id": tid, "monthly_ils": m_ils, "annual_savings_ils": round(m_ils * 12.0, 2), "reason": mask_israeli_id(_ss.mask_pan(reason.strip())), "account_hint": mask_israeli_id(_ss.mask_pan(account_hint.strip())), "hitl_required": True, "executed": False, "allow_auto_approve": False, "approval_action": "subscription_cancel_draft", "risk_level": "HIGH"}


__all__ = ["get_burn_summary", "list_subscriptions", "propose_cancel_draft", "scan_subscriptions"]

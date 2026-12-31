"""Local SQLite store, anomaly detection, tiered renewals, and Hebrew appeal drafting (Phase 42)."""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from shared.il_bills_guard import sanitize_and_redact_il_bill
from shared.schemas_phase42_il_bills import (
    ANOMALY_SPIKE_PCT,
    IL_BILLS_SEND_APPEAL_ACTION,
    RENEWAL_ALERT_DAYS,
    AnomalySeverity,
    BillAnomaly,
    IlBillCategory,
    RenewalItem,
    RenewalSeverity,
)

NON_LEGAL_ADVICE_DISCLAIMER = "הבהרה: מסמך זה הינו טיוטת עזר בלבד ואינו מהווה ייעוץ משפטי או תחליף לייעוץ עורך דין מוסמך."
_REC_DDL = "CREATE TABLE IF NOT EXISTS il_bills_records (bill_id TEXT, tenant_id TEXT, provider TEXT, category TEXT, amount REAL, currency TEXT, due_date TEXT, reference_number TEXT, period TEXT, status TEXT, untrusted_data TEXT, created_at TEXT, PRIMARY KEY (tenant_id, bill_id))"
_REN_DDL = "CREATE TABLE IF NOT EXISTS il_bills_renewals (bill_id TEXT, tenant_id TEXT, provider TEXT, category TEXT, due_date TEXT, amount REAL, currency TEXT, reference_number TEXT, PRIMARY KEY (tenant_id, bill_id))"


def _norm_tenant(tenant_id: str | None) -> str: return (tenant_id or "default").strip() or "default"
def _parse_date(raw: str | None) -> date | None:
    try: return date.fromisoformat((raw or "").strip()[:10]) if (raw or "").strip() else None  # noqa: E701
    except ValueError: return None  # noqa: E701
def _norm_cat(raw: Any) -> IlBillCategory:
    try: return IlBillCategory(str(raw.value if isinstance(raw, IlBillCategory) else (raw or "")).strip().lower())  # noqa: E701
    except ValueError: return IlBillCategory.OTHER  # noqa: E701


def _redact_str(val: Any) -> str:
    return sanitize_and_redact_il_bill(str(val or ""))[0].strip()


class IlBillsStore:
    """Tenant-isolated local SQLite store for bill records and renewal vault items."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path, self._lock = db_path or os.getenv("IL_BILLS_DB_PATH", "data/il_bills.sqlite3"), threading.Lock()
        if self.db_path != ":memory:": Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)  # noqa: E701
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            for ddl in (_REC_DDL, "CREATE INDEX IF NOT EXISTS idx_il_bills_rec_tenant ON il_bills_records (tenant_id)", _REN_DDL, "CREATE INDEX IF NOT EXISTS idx_il_bills_ren_tenant ON il_bills_renewals (tenant_id)"):
                self._conn.execute(ddl)

    def save_record(self, tenant_id: str, record: dict[str, Any]) -> dict[str, Any]:
        tid = _norm_tenant(tenant_id)
        bid = _redact_str(record.get("bill_id") or f"bill-{datetime.now(UTC).strftime('%Y%m%d%H%M%S%f')[:18]}")
        due_raw = record.get("due_date")
        row = {
            "bill_id": bid, "tenant_id": tid, "provider": _redact_str(record.get("provider")),
            "category": _norm_cat(_redact_str(record.get("category"))).value,
            "amount": float(record["amount"]) if record.get("amount") is not None else None,
            "currency": _redact_str(record.get("currency") or "ILS"),
            "due_date": _redact_str(due_raw) if due_raw is not None else None,
            "reference_number": _redact_str(record.get("reference_number")),
            "period": _redact_str(record.get("period")),
            "status": _redact_str(record.get("status") or "open"),
            "untrusted_data": _redact_str(record.get("untrusted_data")),
            "created_at": str(record.get("created_at") or datetime.now(UTC).isoformat()),
        }
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO il_bills_records VALUES (:bill_id,:tenant_id,:provider,:category,:amount,:currency,:due_date,:reference_number,:period,:status,:untrusted_data,:created_at)", row)
        return row

    def list_records(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._lock: return [dict(r) for r in self._conn.execute("SELECT * FROM il_bills_records WHERE tenant_id = ? ORDER BY due_date ASC, bill_id ASC", (_norm_tenant(tenant_id),)).fetchall()]  # noqa: E701

    def save_renewal(self, tenant_id: str, item: dict[str, Any]) -> dict[str, Any]:
        row = {"bill_id": str(item.get("bill_id") or "").strip(), "tenant_id": _norm_tenant(tenant_id), "provider": str(item.get("provider") or ""), "category": _norm_cat(item.get("category")).value, "due_date": str(item.get("due_date") or ""), "amount": float(item["amount"]) if item.get("amount") is not None else None, "currency": str(item.get("currency") or "ILS"), "reference_number": str(item.get("reference_number") or "")}
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO il_bills_renewals VALUES (:bill_id,:tenant_id,:provider,:category,:due_date,:amount,:currency,:reference_number)", row)
        return row

    def seed_renewals(self, tenant_id: str, *, today: date | None = None) -> None:
        tid, base = _norm_tenant(tenant_id), today or date.today()
        for bid, prov, cat, days, amt, ref in (("ren-car-test", "משרד התחבורה", "car_test", 3, 115.0, "TEST-2026"), ("ren-car-ins", "ביטוח ישיר", "car_insurance", 14, 4200.0, "INS-2026"), ("ren-license", "משרד התחבורה", "drivers_license", 30, 480.0, "LIC-2026"), ("ren-passport", "רשות האוכלוסין", "passport", 120, 285.0, "PASS-2026")):
            self.save_renewal(tid, {"bill_id": bid, "provider": prov, "category": cat, "due_date": (base + timedelta(days=days)).isoformat(), "amount": amt, "reference_number": ref})

    def get_renewals(self, tenant_id: str, *, seed_defaults: bool = True, today: date | None = None) -> list[dict[str, Any]]:
        tid = _norm_tenant(tenant_id)
        with self._lock: rows = self._conn.execute("SELECT * FROM il_bills_renewals WHERE tenant_id = ? ORDER BY due_date ASC", (tid,)).fetchall()  # noqa: E701
        if not rows and seed_defaults:
            self.seed_renewals(tid, today=today)
            with self._lock: rows = self._conn.execute("SELECT * FROM il_bills_renewals WHERE tenant_id = ? ORDER BY due_date ASC", (tid,)).fetchall()  # noqa: E701
        return [dict(r) for r in rows]

    def reset(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM il_bills_records")
            self._conn.execute("DELETE FROM il_bills_renewals")


def _build_anomaly(rec: dict[str, Any], baseline: float, is_dup: bool, spike_thr: float) -> BillAnomaly:
    amt = float(rec.get("amount") or 0.0)
    pct = round(((amt - baseline) / baseline) * 100.0, 2) if baseline > 0 else 0.0
    is_spike = baseline > 0 and pct >= spike_thr
    is_anom = is_spike or is_dup
    kind = "spike_and_duplicate" if (is_spike and is_dup) else ("duplicate" if is_dup else ("spike" if is_spike else "none"))
    sev = AnomalySeverity.HIGH if (is_dup and is_spike) or pct >= 50.0 else (AnomalySeverity.MEDIUM if is_anom else AnomalySeverity.LOW)
    reason = "; ".join(p for p in (f"חריגה של {pct:.1f}% מהממוצע" if is_spike else "", "חשד לחיוב כפול" if is_dup else "") if p) or "תקין"
    return BillAnomaly(bill_id=str(rec.get("bill_id") or ""), provider=str(rec.get("provider") or ""), category=_norm_cat(rec.get("category")), amount=amt, baseline_avg=round(baseline, 2), spike_pct=pct, is_anomaly=is_anom, is_duplicate=is_dup, anomaly_type=kind, severity=sev, reason=reason, currency=str(rec.get("currency") or "ILS"), due_date=rec.get("due_date"), reference_number=str(rec.get("reference_number") or ""))


def _is_duplicate_pair(a: dict[str, Any], b: dict[str, Any]) -> bool:
    pa, pb = str(a.get("provider") or "").strip().lower(), str(b.get("provider") or "").strip().lower()
    if not pa or pa != pb or abs(float(a.get("amount") or 0.0) - float(b.get("amount") or 0.0)) > 0.01: return False  # noqa: E701
    ra, rb = str(a.get("reference_number") or "").strip().lower(), str(b.get("reference_number") or "").strip().lower()
    if ra and rb and ra == rb: return True  # noqa: E701
    da, db = _parse_date(a.get("due_date")), _parse_date(b.get("due_date"))
    return (abs((da - db).days) <= 7) if (da and db) else (not ra and not rb)


def detect_anomalies(
    records: list[dict[str, Any]] | None = None, *, amount: float | None = None, provider: str = "",
    category: IlBillCategory | str = IlBillCategory.OTHER, historical_amounts: list[float] | None = None,
    bill_id: str = "", currency: str = "ILS", due_date: str | None = None, reference_number: str = "",
    spike_pct_threshold: float = ANOMALY_SPIKE_PCT,
) -> list[BillAnomaly]:
    """Detect billing spikes (>=25%) vs baseline and duplicate charges (same provider/amount/date or ref)."""
    hist = [float(x) for x in (historical_amounts or []) if x is not None and float(x) > 0]
    if records is None or (not records and amount is not None):
        if amount is None: return []  # noqa: E701
        return [_build_anomaly({"bill_id": bill_id, "provider": provider, "category": category, "amount": float(amount), "currency": currency, "due_date": due_date, "reference_number": reference_number}, (sum(hist) / len(hist)) if hist else float(amount), False, spike_pct_threshold)]
    out: list[BillAnomaly] = []
    for idx, rec in enumerate(records):
        if rec.get("amount") is None: continue  # noqa: E701
        key = (str(rec.get("provider") or "").strip().lower(), _norm_cat(rec.get("category")).value)
        peers = [float(o["amount"]) for j, o in enumerate(records) if j != idx and o.get("amount") is not None and (str(o.get("provider") or "").strip().lower(), _norm_cat(o.get("category")).value) == key]
        baseline = (sum(hist) / len(hist)) if (len(records) == 1 and hist) else ((sum(peers) / len(peers)) if peers else ((sum(hist) / len(hist)) if hist else float(rec["amount"])))
        out.append(_build_anomaly(rec, baseline, any(_is_duplicate_pair(rec, o) for j, o in enumerate(records) if j < idx and o.get("amount") is not None), spike_pct_threshold))
    return out


def list_renewals(tenant_id: str = "default", *, store: IlBillsStore | None = None, records: list[dict[str, Any]] | None = None, today: date | None = None, max_days: int | None = None, seed_defaults: bool = True) -> list[RenewalItem]:
    """Return tenant-isolated renewal vault items classified across 30/14/3-day urgency tiers."""
    tid, ref_today, (t30, t14, t3) = _norm_tenant(tenant_id), today or date.today(), RENEWAL_ALERT_DAYS
    raw_items = records if records is not None else (store.get_renewals(tid, seed_defaults=seed_defaults, today=ref_today) if store else [])
    items: list[RenewalItem] = []
    for rec in raw_items:
        if (due := _parse_date(rec.get("due_date"))) is None: continue  # noqa: E701
        days = (due - ref_today).days
        if max_days is not None and days > max_days: continue  # noqa: E701
        sev, thr, urgent = (RenewalSeverity.OVERDUE, 0, True) if days < 0 else ((RenewalSeverity.CRITICAL_3D, t3, True) if days <= t3 else ((RenewalSeverity.WARNING_14D, t14, True) if days <= t14 else ((RenewalSeverity.UPCOMING_30D, t30, False) if days <= t30 else (RenewalSeverity.OK, t30, False))))
        items.append(RenewalItem(bill_id=str(rec.get("bill_id") or ""), tenant_id=tid, provider=str(rec.get("provider") or ""), category=_norm_cat(rec.get("category")), due_date=due.isoformat(), days_remaining=days, threshold_days=thr, severity=sev, amount=float(rec["amount"]) if rec.get("amount") is not None else None, currency=str(rec.get("currency") or "ILS"), reference_number=str(rec.get("reference_number") or ""), urgent=urgent))
    return sorted(items, key=lambda it: (it.days_remaining, it.bill_id))


def draft_appeal_letter(*, bill_id: str = "", provider: str = "", category: IlBillCategory | str = IlBillCategory.OTHER, amount: float | None = None, currency: str = "ILS", due_date: str | None = None, reference_number: str = "", appeal_reason: str = "", doc_text: str = "", tenant_id: str = "default") -> dict[str, Any]:
    """Draft a formal Hebrew appeal letter with redacted PII and an explicit non-legal-advice disclaimer."""
    masked: list[str] = []
    def _clean(val: str) -> str:
        text, found = sanitize_and_redact_il_bill(val)
        masked.extend(tag for tag in found if tag not in masked)
        return text
    c_bid = _clean(bill_id) if bill_id else ""
    c_prov, c_ref = _clean(provider or "הגורם המנפיק"), _clean(reference_number or c_bid or "ללא אסמכתא")
    c_due = _clean(due_date) if due_date else "לא צוין"
    c_cat = _norm_cat(_clean(str(category.value if isinstance(category, IlBillCategory) else category))).value
    c_reason = _clean(appeal_reason or "בקשה לבדיקה חוזרת של גובה החיוב / הדוח.")
    if doc_text: _clean(doc_text)  # noqa: E701
    final_bid, amt_line = (c_bid or c_ref), (f"{amount:.2f} {currency}" if amount is not None else "לא צוין")
    subject = f"הנדון: ערעור / בקשה לבדיקה חוזרת — {c_prov} (אסמכתא: {c_ref})"
    letter = f"תאריך: {date.today().isoformat()}\nלכבוד: {c_prov}\n{subject}\n\nשלום רב,\nהנני פונה בבקשה לבחינה חוזרת ולעיון מחדש בחיוב/מסמך מזהה '{final_bid}' (קטגוריה: {c_cat}, סכום: {amt_line}, מועד אחרון: {c_due}).\nנימוקי הערעור: {c_reason}\n\nאבקש לקבל את החלטתכם המנומקת בכתב בהקדם.\nבברכה,\nפונה מאושר\n\n{NON_LEGAL_ADVICE_DISCLAIMER}"
    return {"bill_id": final_bid, "tenant_id": _norm_tenant(tenant_id), "provider": c_prov, "category": c_cat, "due_date": (c_due if due_date else None), "reference_number": c_ref, "language": "he", "subject": subject, "letter": letter, "disclaimer": NON_LEGAL_ADVICE_DISCLAIMER, "masked_entities": masked, "requires_hitl_approval": True, "hitl_action_type": IL_BILLS_SEND_APPEAL_ACTION}


__all__ = ["NON_LEGAL_ADVICE_DISCLAIMER", "IlBillsStore", "detect_anomalies", "draft_appeal_letter", "list_renewals"]

"""Israeli Smart Bills & Gov Renewal Radar engine (Phase 27, MCP #65)."""

from __future__ import annotations

import threading
from datetime import date
from typing import Any
from uuid import uuid4

from services.israel_lifeops_service.bills_radar_rules import (
    ANOMALY_THRESHOLD_PCT,
    CATEGORY_LABELS_HE,
    MAX_UNTRUSTED_LEN,
    classify_renewal_urgency,
    normalize_category,
    redact_israel_pii,
)
from services.israel_lifeops_service.config import wrap_untrusted_data
from shared.events_topics import TOPIC_IL_BILL_ANOMALY_DETECTED, TOPIC_IL_RENEWAL_ALERT
from shared.schemas_israel_bills import (
    ILBillAnomalyReport,
    ILBillIngestRequest,
    ILBillRecord,
    ILDisputeDraftRequest,
    ILDisputeDraftResponse,
    ILRadarSummaryResponse,
    ILRenewalItem,
)

__all__ = [
    "ANOMALY_THRESHOLD_PCT",
    "BillNotFoundError",
    "BillsRadarStore",
    "DEFAULT_BILLS_STORE",
    "classify_renewal_urgency",
    "normalize_category",
    "redact_israel_pii",
]


class BillNotFoundError(LookupError):
    """Raised when a bill_id does not exist for the requested tenant_id."""


def _eval_anomaly(prior_amounts: list[float], amount_ils: float) -> tuple[float, float, bool]:
    recent = prior_amounts[-3:]
    if not recent:
        return 0.0, 0.0, False
    raw_baseline = sum(recent) / len(recent)
    if raw_baseline <= 0:
        return 0.0, 0.0, False
    raw_delta = ((amount_ils - raw_baseline) / raw_baseline) * 100.0
    return round(raw_baseline, 2), round(raw_delta, 2), raw_delta > ANOMALY_THRESHOLD_PCT


def _to_renewal(bill: ILBillRecord, today: date | None) -> ILRenewalItem:
    days, urgency = classify_renewal_urgency(bill.due_date or "", today=today)
    return ILRenewalItem(
        bill_id=bill.bill_id, category=bill.category, provider=bill.provider, due_date=bill.due_date or "",
        days_remaining=days, urgency=urgency, amount_ils=bill.amount_ils, tenant_id=bill.tenant_id,
    )


class BillsRadarStore:
    """Thread-safe, tenant-isolated, bill_sha256-idempotent store for Israeli bills."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bills: dict[tuple[str, str], ILBillRecord] = {}
        self._sha_index: dict[tuple[str, str], str] = {}
        self._history: dict[tuple[str, str], list[float]] = {}
        self._evals: dict[tuple[str, str], ILBillAnomalyReport] = {}

    def ingest(self, req: ILBillIngestRequest, *, today: date | None = None) -> dict[str, Any]:
        """Ingest a bill idempotently, evaluate >25% anomaly & urgency, and prepare PII-safe events."""
        tenant, sha = req.tenant_id.strip(), req.bill_sha256.strip()
        category = normalize_category(req.category, req.provider)
        clean_provider, mask_p = redact_israel_pii(req.provider.strip())
        clean_period, mask_bp = redact_israel_pii(req.billing_period.strip())
        clean_notes, mask_n = redact_israel_pii((req.notes or "")[:MAX_UNTRUSTED_LEN])
        masked = sorted(set(mask_p + mask_bp + mask_n))
        wrapped_notes = wrap_untrusted_data(clean_notes, "il_bills") if clean_notes else ""
        due_clean = req.due_date.strip()[:10] if req.due_date and req.due_date.strip() else None
        if due_clean:
            date.fromisoformat(due_clean)
        events: list[tuple[str, dict[str, Any]]] = []
        with self._lock:
            if (tenant, sha) in self._sha_index:
                bill = self._bills[(tenant, self._sha_index[(tenant, sha)])]
                ev = self._evals.get((tenant, bill.bill_id))
                return {
                    "ok": True, "deduplicated": True, "bill_id": bill.bill_id,
                    "bill": bill.model_dump(mode="json"),
                    "anomaly_detected": bool(ev and ev.anomaly_detected),
                    "baseline_avg_ils": ev.baseline_avg_ils if ev else 0.0,
                    "delta_percent": ev.delta_percent if ev else 0.0,
                    "pii_redacted": True, "events": events,
                }
            bill_id, amount = f"bill-{uuid4().hex[:12]}", round(req.amount_ils, 2)
            baseline, delta, is_anom = _eval_anomaly(self._history.get((tenant, category), []), amount)
            record = ILBillRecord(
                bill_id=bill_id, bill_sha256=sha, category=category,
                provider=clean_provider[:120] or "unknown", amount_ils=amount,
                due_date=due_clean, billing_period=clean_period[:32], tenant_id=tenant,
                untrusted_notes=wrapped_notes, pii_redacted=bool(masked), masked_entities=masked,
            )
            self._bills[(tenant, bill_id)], self._sha_index[(tenant, sha)] = record, bill_id
            self._history.setdefault((tenant, category), []).append(amount)
            report = ILBillAnomalyReport(
                bill_id=bill_id, category=category, provider=record.provider, amount_ils=amount,
                baseline_avg_ils=baseline, delta_percent=delta, anomaly_detected=is_anom, tenant_id=tenant,
            )
            self._evals[(tenant, bill_id)] = report
            if is_anom:
                events.append((TOPIC_IL_BILL_ANOMALY_DETECTED, report.model_dump(mode="json")))
        renewal_dump: dict[str, Any] | None = None
        if due_clean:
            item = _to_renewal(record, today)
            renewal_dump = item.model_dump(mode="json")
            if item.urgency in ("urgent_7d", "overdue"):
                events.append((TOPIC_IL_RENEWAL_ALERT, renewal_dump))
        return {
            "ok": True, "deduplicated": False, "bill_id": bill_id, "bill": record.model_dump(mode="json"),
            "anomaly_detected": is_anom, "baseline_avg_ils": baseline, "delta_percent": delta,
            "renewal": renewal_dump, "pii_redacted": True, "masked_entities": masked, "events": events,
        }

    def radar(
        self, tenant_id: str = "default", *, today: date | None = None
    ) -> tuple[ILRadarSummaryResponse, list[tuple[str, dict[str, Any]]]]:
        """Return tenant-isolated anomalies, renewals, urgent alerts, and Kafka alert payloads."""
        tenant = (tenant_id or "default").strip()
        with self._lock:
            bills = [b for (t, _), b in self._bills.items() if t == tenant]
            anomalies = [a for (t, _), a in self._evals.items() if t == tenant and a.anomaly_detected]
        renewals = sorted((_to_renewal(b, today) for b in bills if b.due_date), key=lambda r: r.days_remaining)
        urgent = [r for r in renewals if r.urgency in ("urgent_7d", "overdue")]
        events = [(TOPIC_IL_RENEWAL_ALERT, r.model_dump(mode="json")) for r in urgent]
        summary = ILRadarSummaryResponse(
            ok=True, tenant_id=tenant, anomalies=anomalies, renewals=renewals, urgent_alerts=urgent,
            urgent_count=len(urgent), total_monthly_bills_ils=round(sum(b.amount_ils for b in bills), 2),
            bill_count=len(bills), pii_redacted=True,
        )
        return summary, events

    def draft_dispute(self, req: ILDisputeDraftRequest) -> ILDisputeDraftResponse:
        """Build a polite Hebrew dispute draft (HITL-required, never auto-sent, PII stripped)."""
        tenant, bill_id = req.tenant_id.strip(), req.bill_id.strip()
        with self._lock:
            bill, ev = self._bills.get((tenant, bill_id)), self._evals.get((tenant, bill_id))
        if bill is None:
            raise BillNotFoundError(f"Bill '{bill_id}' was not found for tenant '{tenant}'.")
        clean_reason, mask_r = redact_israel_pii((req.reason or "")[:MAX_UNTRUSTED_LEN])
        safe_ctx = wrap_untrusted_data(clean_reason, "il_dispute_reason") if clean_reason else bill.untrusted_notes
        cat_he = CATEGORY_LABELS_HE.get(bill.category, bill.category)
        anom_line = (
            f"זוהה חיוב על סך {bill.amount_ils:.2f} ₪ לעומת ממוצע תלת-חודשי של "
            f"{ev.baseline_avg_ils:.2f} ₪ (עלייה של {ev.delta_percent:.1f}%)."
            if ev and ev.anomaly_detected
            else f"מבוקשת בדיקה ופירוט עבור חיוב בסך {bill.amount_ils:.2f} ₪."
        )
        body = (
            f"שלום רב לצוות שירות הלקוחות של {bill.provider},\n\n"
            f"אנו פונים בבקשה לבדיקה חוזרת של חשבון {cat_he} (מזהה פנימי: {bill.bill_id}).\n{anom_line}\n"
            "נודה לקבלת פירוט צריכה/חישוב מעודכן והסבר בכתב לפני מועד החיוב.\n\n"
            "בברכה,\nמערכת DevWorkspace Ops Crew (טיוטה לאישור אנושי בלבד — טרם נשלחה)."
        )
        return ILDisputeDraftResponse(
            ok=True, bill_id=bill.bill_id, tenant_id=tenant, category=bill.category, provider=bill.provider,
            subject_he=f"פנייה לבדיקת חיוב חריג — {cat_he} ({bill.provider})", draft_body=body,
            untrusted_context=safe_ctx, anomaly_detected=bool(ev and ev.anomaly_detected),
            baseline_avg_ils=ev.baseline_avg_ils if ev else 0.0,
            delta_percent=ev.delta_percent if ev else 0.0,
            hitl_required=True, sent=False, pii_redacted=True,
            masked_entities=sorted(set(bill.masked_entities + mask_r)),
        )

    def reset(self) -> None:
        with self._lock:
            self._bills.clear()
            self._sha_index.clear()
            self._history.clear()
            self._evals.clear()


DEFAULT_BILLS_STORE = BillsRadarStore()

"""Idempotent receipt-to-budget classifier and monthly ILS cap evaluator (Phase 26)."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any

from services.document_ingestion_service.ocr_engine import redact_pii, wrap_untrusted_data
from shared.events_topics import TOPIC_RECEIPT_BUDGET_SYNCED
from shared.schemas_receipt_budget import (
    BudgetAlertStatus,
    BudgetCategory,
    BudgetThresholdAlert,
    CategoryBudgetRule,
    MonthlyBudgetSummary,
    ReceiptBudgetEntry,
)

logger = logging.getLogger(__name__)

DEFAULT_CATEGORY_RULES: dict[BudgetCategory, CategoryBudgetRule] = {
    "groceries": CategoryBudgetRule(category="groceries", monthly_cap_ils=2500.0, warning_ratio=0.80),
    "fuel": CategoryBudgetRule(category="fuel", monthly_cap_ils=1200.0, warning_ratio=0.80),
    "dining": CategoryBudgetRule(category="dining", monthly_cap_ils=1000.0, warning_ratio=0.80),
    "tech": CategoryBudgetRule(category="tech", monthly_cap_ils=1500.0, warning_ratio=0.80),
    "other": CategoryBudgetRule(category="other", monthly_cap_ils=1000.0, warning_ratio=0.80),
}

_CATEGORY_KEYWORDS: tuple[tuple[BudgetCategory, tuple[str, ...]], ...] = (
    ("groceries", ("רמי לוי", "שופרסל", "ויקטורי", "יוחננוף", "אושר עד", "am:pm", "supermarket", "rami levy", "shufersal", "grocer")),
    ("fuel", ("פז", "דלק", "סונול", "דור אלון", "ten", "paz", "sonol", "delek", "fuel", "gas")),
    ("dining", ("מסעדה", "קפה", "ארומה", "וולט", "wolt", "cafe", "coffee", "pizza", "burger", "restaurant", "dining", "bistro")),
    ("tech", ("ksp", "ivory", "אייבורי", "באג", "bug", "apple", "aws", "github", "openai", "google cloud", "cloud")),
)


def classify_merchant(merchant: str) -> BudgetCategory:
    """Classify a Hebrew or English merchant name into a normalized budget category."""
    low = (merchant or "").strip().lower()
    for category, keywords in _CATEGORY_KEYWORDS:
        if any(kw in low for kw in keywords):
            return category
    return "other"


def _evaluate_status(spent: float, rule: CategoryBudgetRule) -> tuple[BudgetAlertStatus, float]:
    util = round((spent / rule.monthly_cap_ils) * 100.0, 2) if rule.monthly_cap_ils > 0 else 0.0
    if util >= 100.0:
        return "exceeded", util
    if util >= (rule.warning_ratio * 100.0):
        return "warning", util
    return "ok", util


class ReceiptBudgetSyncStore:
    """Tenant-isolated, doc_sha256-idempotent in-memory budget sync store."""

    def __init__(self, rules: dict[BudgetCategory, CategoryBudgetRule] | None = None) -> None:
        self._lock = threading.Lock()
        self.rules: dict[BudgetCategory, CategoryBudgetRule] = dict(rules or DEFAULT_CATEGORY_RULES)
        self._entries: dict[tuple[str, str], ReceiptBudgetEntry] = {}

    def sync_receipt(
        self,
        *,
        doc_sha256: str,
        merchant: str,
        total_ils: float,
        month: str | None = None,
        tenant_id: str = "default",
        raw_ocr_text: str = "",
        category_override: BudgetCategory | None = None,
        event_bus: Any | None = None,
    ) -> dict[str, Any]:
        """Classify and record a receipt idempotently by (tenant_id, doc_sha256)."""
        clean_hash = (doc_sha256 or "").strip()
        if not clean_hash:
            raise ValueError("doc_sha256 is required for idempotent budget sync")
        target_month = (month or datetime.now(UTC).strftime("%Y-%m")).strip()
        clean_merchant, masked_m = redact_pii((merchant or "unknown").strip())
        clean_ocr, masked_o = redact_pii((raw_ocr_text or "")[:500])
        masked = sorted(set(masked_m + masked_o))
        safe_ocr = wrap_untrusted_data(clean_ocr, source="receipt_ocr") if clean_ocr else ""
        category: BudgetCategory = category_override or classify_merchant(clean_merchant)
        amount = round(max(0.0, float(total_ils)), 2)

        with self._lock:
            key = (tenant_id, clean_hash)
            if key in self._entries:
                existing = self._entries[key]
                spent = self._category_total_locked(tenant_id, existing.month, existing.category)
                rule = self.rules[existing.category]
                status, util = _evaluate_status(spent, rule)
                return {
                    "ok": True,
                    "deduplicated": True,
                    "category": existing.category,
                    "month": existing.month,
                    "spent_ils": spent,
                    "alert_status": status,
                    "utilization_percent": util,
                    "event_published": False,
                }
            entry = ReceiptBudgetEntry(
                doc_sha256=clean_hash,
                merchant=clean_merchant[:120] or "unknown",
                total_ils=amount,
                category=category,
                month=target_month,
                tenant_id=tenant_id,
                untrusted_ocr_excerpt=safe_ocr,
                masked_entities=masked,
            )
            self._entries[key] = entry
            spent = self._category_total_locked(tenant_id, target_month, category)

        rule = self.rules[category]
        status, util = _evaluate_status(spent, rule)
        event_payload = {
            "doc_sha256": clean_hash,
            "merchant": entry.merchant,
            "category": category,
            "month": target_month,
            "total_ils": amount,
            "spent_ils": spent,
            "alert_status": status,
            "utilization_percent": util,
            "tenant_id": tenant_id,
        }
        published = False
        if event_bus is not None and hasattr(event_bus, "append"):
            event_bus.append({"topic": TOPIC_RECEIPT_BUDGET_SYNCED, "payload": event_payload})
            published = True
        logger.info("topic=%s sha=%s cat=%s status=%s", TOPIC_RECEIPT_BUDGET_SYNCED, clean_hash[:12], category, status)
        return {"ok": True, "deduplicated": False, **event_payload, "masked_entities": masked, "event_published": published}

    def _category_total_locked(self, tenant_id: str, month: str, category: BudgetCategory) -> float:
        return round(
            sum(
                e.total_ils
                for e in self._entries.values()
                if e.tenant_id == tenant_id and e.month == month and e.category == category
            ),
            2,
        )

    def summary(self, month: str | None = None, *, tenant_id: str = "default") -> MonthlyBudgetSummary:
        """Compute tenant-isolated monthly ILS totals and threshold alerts."""
        target_month = (month or datetime.now(UTC).strftime("%Y-%m")).strip()
        with self._lock:
            rows = [e for e in self._entries.values() if e.tenant_id == tenant_id and e.month == target_month]
        totals: dict[str, float] = {cat: 0.0 for cat in self.rules}
        for row in rows:
            totals[row.category] = round(totals.get(row.category, 0.0) + row.total_ils, 2)
        categories: dict[str, dict[str, float | str]] = {}
        alerts: list[BudgetThresholdAlert] = []
        for cat, rule in self.rules.items():
            spent = totals.get(cat, 0.0)
            status, util = _evaluate_status(spent, rule)
            categories[cat] = {
                "spent_ils": spent,
                "cap_ils": rule.monthly_cap_ils,
                "utilization_percent": util,
                "alert_status": status,
            }
            if status in ("warning", "exceeded"):
                alerts.append(BudgetThresholdAlert(
                    category=cat, month=target_month, alert_status=status,
                    spent_ils=spent, monthly_cap_ils=rule.monthly_cap_ils,
                    utilization_percent=util, tenant_id=tenant_id,
                ))
        return MonthlyBudgetSummary(
            ok=True, month=target_month, tenant_id=tenant_id,
            total_ils=round(sum(totals.values()), 2), receipt_count=len(rows),
            categories=categories, alerts=alerts,
        )

    def reset(self) -> None:
        with self._lock:
            self._entries.clear()


DEFAULT_BUDGET_STORE = ReceiptBudgetSyncStore()

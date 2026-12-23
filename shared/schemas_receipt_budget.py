"""Phase 26 shared schemas for Smart Receipt-to-Budget Sync."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

BudgetCategory = Literal["groceries", "fuel", "dining", "tech", "other"]
BudgetAlertStatus = Literal["ok", "warning", "exceeded"]


class CategoryBudgetRule(BaseModel):
    """Monthly ILS spending cap and warning threshold for a budget category."""

    category: BudgetCategory
    monthly_cap_ils: float = Field(..., gt=0)
    warning_ratio: float = Field(default=0.80, gt=0, le=1.0)


class ReceiptBudgetEntry(BaseModel):
    """Normalized, PII-stripped receipt entry linked to monthly budget tracking."""

    doc_sha256: str = Field(..., min_length=8, max_length=128)
    merchant: str = Field(..., min_length=1, max_length=120)
    total_ils: float = Field(..., ge=0)
    category: BudgetCategory
    month: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    tenant_id: str = "default"
    untrusted_ocr_excerpt: str = ""
    masked_entities: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BudgetThresholdAlert(BaseModel):
    """Threshold alert emitted when category spend reaches 80% or 100%."""

    category: BudgetCategory
    month: str
    alert_status: BudgetAlertStatus
    spent_ils: float
    monthly_cap_ils: float
    utilization_percent: float
    tenant_id: str = "default"


class MonthlyBudgetSummary(BaseModel):
    """Tenant-isolated monthly ILS budget breakdown across categories."""

    ok: bool = True
    month: str
    tenant_id: str = "default"
    currency: str = "ILS"
    total_ils: float = 0.0
    receipt_count: int = 0
    categories: dict[str, dict[str, float | str]] = Field(default_factory=dict)
    alerts: list[BudgetThresholdAlert] = Field(default_factory=list)

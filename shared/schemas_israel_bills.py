"""Phase 27 shared schemas for Israel LifeOps Smart Bills & Gov Radar (MCP #65)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

BillCategory = Literal["arnona", "electricity", "water", "car_insurance", "car_test", "passport", "drivers_license"]
RenewalUrgency = Literal["ok", "upcoming_30d", "urgent_7d", "overdue"]


class ILBillIngestRequest(BaseModel):
    """Request payload for ingesting an Israeli bill or gov renewal item."""

    bill_sha256: str = Field(..., min_length=8, max_length=128)
    category: str = Field(..., min_length=2, max_length=40)
    provider: str = Field(..., min_length=1, max_length=120)
    amount_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    due_date: str | None = Field(default=None, max_length=32)
    billing_period: str = Field(default="", max_length=32)
    notes: str = Field(default="", max_length=2000)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)


class ILBillRecord(BaseModel):
    """Stored, PII-stripped Israeli bill or renewal record."""

    bill_id: str
    bill_sha256: str
    category: BillCategory
    provider: str
    amount_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    due_date: str | None = None
    billing_period: str = ""
    tenant_id: str = "default"
    untrusted_notes: str = ""
    pii_redacted: bool = False
    masked_entities: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ILRenewalItem(BaseModel):
    """Classified government or municipal renewal deadline."""

    bill_id: str
    category: BillCategory
    provider: str
    due_date: str
    days_remaining: int
    urgency: RenewalUrgency
    amount_ils: float = Field(default=0.0, allow_inf_nan=False)
    tenant_id: str = "default"


class ILBillAnomalyReport(BaseModel):
    """Rolling 3-period bill anomaly evaluation result (`> 25%` threshold)."""

    bill_id: str
    category: BillCategory
    provider: str
    amount_ils: float = Field(..., allow_inf_nan=False)
    baseline_avg_ils: float = Field(..., allow_inf_nan=False)
    delta_percent: float = Field(..., allow_inf_nan=False)
    anomaly_detected: bool
    tenant_id: str = "default"


class ILRadarSummaryResponse(BaseModel):
    """Tenant-isolated summary of bill anomalies and upcoming renewals."""

    ok: bool = True
    tenant_id: str = "default"
    anomalies: list[ILBillAnomalyReport] = Field(default_factory=list)
    renewals: list[ILRenewalItem] = Field(default_factory=list)
    urgent_alerts: list[ILRenewalItem] = Field(default_factory=list)
    urgent_count: int = 0
    total_monthly_bills_ils: float = Field(default=0.0, allow_inf_nan=False)
    bill_count: int = 0
    pii_redacted: bool = True


class ILDisputeDraftRequest(BaseModel):
    """Request to generate a HITL-gated Hebrew inquiry or dispute draft."""

    bill_id: str = Field(..., min_length=1, max_length=80)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)
    reason: str = Field(default="", max_length=1000)


class ILDisputeDraftResponse(BaseModel):
    """Read-only Hebrew dispute draft requiring human HITL approval."""

    ok: bool = True
    bill_id: str
    tenant_id: str
    category: BillCategory
    provider: str
    subject_he: str
    draft_body: str
    untrusted_context: str = ""
    anomaly_detected: bool = False
    baseline_avg_ils: float = Field(default=0.0, allow_inf_nan=False)
    delta_percent: float = Field(default=0.0, allow_inf_nan=False)
    hitl_required: bool = True
    sent: bool = False
    pii_redacted: bool = True
    masked_entities: list[str] = Field(default_factory=list)

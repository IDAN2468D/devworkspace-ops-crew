"""Phase 35A shared Pydantic schemas for Subscription Vampire Hunter (#40, MCP #78)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

SubscriptionCadence = Literal["monthly", "annual", "weekly", "quarterly", "unknown"]
SubscriptionFlag = Literal["price_hike", "duplicate_plan", "unused_candidate", "normal"]

_PAN_RE = re.compile(
    r"(?<![\d.])(?:\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{1,7}|\d{4}[ -]\d{6}[ -]\d{5}|\d{13,19})(?!\d)"
)


def mask_pan(text: str) -> str:
    """Mask credit/debit card numbers (PANs), preserving only the last 4 digits."""
    if not text:
        return ""

    def _repl(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19:
            return f"****-****-****-{digits[-4:]}"
        return match.group(0)

    return _PAN_RE.sub(_repl, text)


class SubscriptionRecord(BaseModel):
    sub_id: str = ""
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    vendor: str = Field(..., min_length=1, max_length=120)
    amount_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    previous_amount_ils: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    cadence: SubscriptionCadence = "monthly"
    monthly_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    annual_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    price_hike_pct: float = Field(default=0.0, allow_inf_nan=False)
    price_hike_alert: bool = False
    duplicate: bool = False
    card_last4_masked: str = ""
    flags: list[SubscriptionFlag] = Field(default_factory=list)
    last_charged_at: str = ""
    updated_at: str = ""


class SubscriptionScanRequest(BaseModel):
    statement_text: str = Field(default="", max_length=50000)
    rows: list[dict[str, object]] = Field(default_factory=list)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    hike_threshold_pct: float = Field(default=10.0, ge=0.0, le=500.0, allow_inf_nan=False)


class SubscriptionScanReport(BaseModel):
    tenant_id: str = "default"
    subscriptions: list[SubscriptionRecord] = Field(default_factory=list)
    price_hikes: list[SubscriptionRecord] = Field(default_factory=list)
    duplicates: list[str] = Field(default_factory=list)
    monthly_burn_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    annual_burn_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    masked_pan_count: int = Field(default=0, ge=0)
    untrusted_source: str = "subs_statement"
    summary_he: str = ""
    read_only: bool = True


class SubscriptionBurnSummary(BaseModel):
    tenant_id: str = "default"
    count: int = Field(default=0, ge=0)
    monthly_burn_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    annual_burn_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    hike_count: int = Field(default=0, ge=0)
    duplicate_count: int = Field(default=0, ge=0)
    top_vendors: list[str] = Field(default_factory=list)


class SubscriptionCancelDraftRequest(BaseModel):
    vendor: str = Field(..., min_length=1, max_length=120)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    reason: str = Field(default="", max_length=500)
    monthly_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    account_hint: str = Field(default="", max_length=120)


__all__ = [
    "SubscriptionBurnSummary",
    "SubscriptionCadence",
    "SubscriptionCancelDraftRequest",
    "SubscriptionFlag",
    "SubscriptionRecord",
    "SubscriptionScanReport",
    "SubscriptionScanRequest",
    "mask_pan",
]

"""Phase 35D shared Pydantic schemas for Vehicle & EV Maintenance Ops (#42, MCP #81)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

EnergyType = Literal["ev", "hybrid", "petrol", "diesel"]
VehicleRenewalKind = Literal["test", "insurance", "service", "license"]
RenewalAlertLevel = Literal["ok", "d30", "d14", "d7", "overdue"]

_IL_ID_RE = re.compile(r"(?<!\d)(\d{8}-?\d)(?!\d)")
_PLATE_7_RE = re.compile(r"(?<!\d)(\d{2})-(\d{3})-(\d{2})(?!\d)")
_PLATE_8_RE = re.compile(r"(?<!\d)(\d{3})-(\d{2})-(\d{3})(?!\d)")


def mask_israeli_id(text: str) -> str:
    """Mask 9-digit Israeli national IDs, preserving only the last 3 digits."""
    if not text:
        return ""

    def _repl(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(1))
        return f"******{digits[-3:]}" if len(digits) == 9 else match.group(0)

    return _IL_ID_RE.sub(_repl, text)


def mask_license_plate(text: str) -> str:
    """Mask Israeli 7- or 8-digit license plates, preserving only the last 2 digits."""
    if not text:
        return ""
    stripped = text.strip()
    if stripped.isdigit() and len(stripped) in (7, 8):
        return f"*****{stripped[-2:]}"
    masked = _PLATE_7_RE.sub(lambda m: f"**-***-{m.group(3)}", text)
    return _PLATE_8_RE.sub(lambda m: f"***-**-*{m.group(3)[-2:]}", masked)


class VehicleRecord(BaseModel):
    vehicle_id: str = ""
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    nickname: str = Field(default="", max_length=80)
    masked_plate: str = Field(default="", max_length=32)
    energy_type: EnergyType = "ev"
    odometer_km: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    test_due_date: str | None = None
    insurance_due_date: str | None = None
    service_due_date: str | None = None
    insurance_annual_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    updated_at: str = ""


class VehicleEnergyLog(BaseModel):
    log_id: str = ""
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    vehicle_id: str = Field(default="default", max_length=64)
    energy_type: EnergyType = "ev"
    distance_km: float = Field(..., gt=0.0, allow_inf_nan=False)
    energy_cost_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    kwh_or_liters: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    cost_per_km_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    logged_at: str = ""


class VehicleRenewalAlert(BaseModel):
    kind: VehicleRenewalKind
    due_date: str
    days_remaining: int
    alert_level: RenewalAlertLevel
    masked_plate: str = ""
    tenant_id: str = "default"


class InsuranceComparisonRequest(BaseModel):
    previous_ils: float = Field(..., gt=0.0, allow_inf_nan=False)
    renewal_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    insurer: str = Field(default="", max_length=120)
    quote_text: str = Field(default="", max_length=20000)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    hike_threshold_pct: float = Field(default=10.0, ge=0.0, le=500.0, allow_inf_nan=False)


class InsuranceComparisonResult(BaseModel):
    tenant_id: str = "default"
    insurer: str = ""
    previous_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    renewal_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    delta_ils: float = Field(..., allow_inf_nan=False)
    hike_pct: float = Field(..., allow_inf_nan=False)
    hike_alert: bool = False
    untrusted_source: str = "insurance_quote"
    masked_quote_excerpt: str = ""
    summary_he: str = ""
    read_only: bool = True


class InsuranceQuoteDraftRequest(BaseModel):
    insurer: str = Field(..., min_length=1, max_length=120)
    target_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    previous_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    renewal_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    masked_plate: str = Field(default="", max_length=32)
    notes: str = Field(default="", max_length=500)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


__all__ = [
    "EnergyType",
    "InsuranceComparisonRequest",
    "InsuranceComparisonResult",
    "InsuranceQuoteDraftRequest",
    "RenewalAlertLevel",
    "VehicleEnergyLog",
    "VehicleRecord",
    "VehicleRenewalAlert",
    "VehicleRenewalKind",
    "mask_israeli_id",
    "mask_license_plate",
]

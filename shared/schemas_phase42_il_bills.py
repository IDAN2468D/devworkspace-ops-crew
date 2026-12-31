"""Pydantic v2 schemas, constants, and typed errors for Phase 42 — IL Gov & Bills Ops."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_DOC_BYTES = 32768
ANOMALY_SPIKE_PCT = 25.0
RENEWAL_ALERT_DAYS: tuple[int, int, int] = (30, 14, 3)

IL_BILLS_SAVE_ACTION, IL_BILLS_SEND_APPEAL_ACTION = "il_bills_save_record", "il_bills_send_appeal"
IL_BILLS_UNTRUSTED_SOURCE = "il_bill_doc"
IL_BILL_PAYMENT_FORBIDDEN, IL_BILL_DOC_TOO_LARGE = "IL_BILL_PAYMENT_FORBIDDEN", "IL_BILL_DOC_TOO_LARGE"
IL_BILL_NOT_FOUND, IL_BILL_INVALID_INPUT, FORBIDDEN = "IL_BILL_NOT_FOUND", "IL_BILL_INVALID_INPUT", "FORBIDDEN"

IL_BILL_ERROR_STATUS: dict[str, int] = {
    IL_BILL_PAYMENT_FORBIDDEN: 403, IL_BILL_DOC_TOO_LARGE: 413,
    IL_BILL_NOT_FOUND: 404, IL_BILL_INVALID_INPUT: 400, FORBIDDEN: 403,
}
FORBIDDEN_PAYMENT_ACTIONS: frozenset[str] = frozenset({"pay", "auto_pay", "execute_payment", "payment"})
_UNTRUSTED_CLOSE_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)

RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
RoleLevel = Literal["viewer", "operator", "developer", "admin"]


class IlBillsAction(StrEnum):
    SUMMARY = "summary"; PARSE = "parse"; ANOMALIES = "anomalies"  # noqa: E702
    RENEWALS = "renewals"; APPEAL = "appeal"; SAVE = "save"; SEND = "send"  # noqa: E702
    PAY = "pay"; AUTO_PAY = "auto_pay"  # noqa: E702


class IlBillCategory(StrEnum):
    ARNONA = "arnona"; ELECTRICITY = "electricity"; WATER = "water"; GAS = "gas"  # noqa: E702
    TRAFFIC_FINE = "traffic_fine"; MUNICIPAL_FINE = "municipal_fine"  # noqa: E702
    BITUACH_LEUMI = "bituach_leumi"; TAX_AUTHORITY = "tax_authority"  # noqa: E702
    CAR_INSURANCE = "car_insurance"; CAR_TEST = "car_test"  # noqa: E702
    PASSPORT = "passport"; DRIVERS_LICENSE = "drivers_license"; OTHER = "other"  # noqa: E702


class RenewalSeverity(StrEnum):
    OK = "ok"; UPCOMING_30D = "upcoming_30d"; WARNING_14D = "warning_14d"  # noqa: E702
    CRITICAL_3D = "critical_3d"; OVERDUE = "overdue"  # noqa: E702


class AnomalySeverity(StrEnum):
    LOW = "low"; MEDIUM = "medium"; HIGH = "high"; CRITICAL = "critical"  # noqa: E702


class IlBillsError(Exception):
    """Typed Phase 42 error carrying machine-readable code and HTTP status."""

    def __init__(self, message: str, *, code: str = IL_BILL_INVALID_INPUT, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code if status_code is not None else IL_BILL_ERROR_STATUS.get(code, 400)


def wrap_untrusted_bill_text(text: str, source: str = IL_BILLS_UNTRUSTED_SOURCE) -> str:
    """Wrap raw bill text inside <untrusted_data> and neutralize closing-tag injection."""
    escaped = _UNTRUSTED_CLOSE_RE.sub("[escaped_closing_tag]", text or "")
    return f'<untrusted_data source="{source}">\n{escaped}\n</untrusted_data>'


class ParsedIlBill(BaseModel):
    model_config = ConfigDict(extra="ignore")
    bill_id: str = ""; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    provider: str = ""; category: IlBillCategory = IlBillCategory.OTHER  # noqa: E702
    amount: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    currency: str = Field(default="ILS", max_length=8); due_date: str | None = None  # noqa: E702
    reference_number: str = ""; period: str = ""  # noqa: E702
    confidence: float = Field(default=1.0, ge=0.0, le=1.0); raw_sha256: str = ""  # noqa: E702
    untrusted_data: str = ""; masked_entities: list[str] = Field(default_factory=list)  # noqa: E702


class BillAnomaly(BaseModel):
    bill_id: str = ""; provider: str = ""; category: IlBillCategory = IlBillCategory.OTHER  # noqa: E702
    amount: float = Field(..., ge=0.0, allow_inf_nan=False)
    baseline_avg: float = Field(..., ge=0.0, allow_inf_nan=False)
    spike_pct: float = Field(..., allow_inf_nan=False)
    is_anomaly: bool = False; is_duplicate: bool = False  # noqa: E702
    anomaly_type: str = ""; severity: AnomalySeverity = AnomalySeverity.LOW  # noqa: E702
    reason: str = ""; currency: str = "ILS"; due_date: str | None = None; reference_number: str = ""  # noqa: E702


class RenewalItem(BaseModel):
    bill_id: str = ""; tenant_id: str = "default"; provider: str = ""  # noqa: E702
    category: IlBillCategory = IlBillCategory.OTHER; due_date: str  # noqa: E702
    days_remaining: int; threshold_days: int = 30  # noqa: E702
    severity: RenewalSeverity = RenewalSeverity.OK
    amount: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    currency: str = "ILS"; reference_number: str = ""; urgent: bool = False  # noqa: E702


class IlBillsRequest(BaseModel):
    action: IlBillsAction = IlBillsAction.SUMMARY
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    role: str = Field(default="viewer", max_length=32); actor: str = Field(default="system", max_length=128)  # noqa: E702
    doc_text: str = ""; bill_id: str | None = None; provider: str = ""  # noqa: E702
    category: IlBillCategory | str = IlBillCategory.OTHER
    amount: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    currency: str = Field(default="ILS", max_length=8); due_date: str | None = None  # noqa: E702
    reference_number: str = ""; historical_amounts: list[float] = Field(default_factory=list)  # noqa: E702
    records: list[dict[str, Any]] = Field(default_factory=list)
    appeal_reason: str = ""; untrusted_data: str = ""  # noqa: E702
    risk_level: RiskLevel = "MEDIUM"; dry_run: bool = True  # noqa: E702

    @field_validator("doc_text")
    @classmethod
    def _check_doc_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_DOC_BYTES:
            raise ValueError(f"{IL_BILL_DOC_TOO_LARGE}: doc_text exceeds {MAX_DOC_BYTES} bytes.")
        return value


class IlBillsResult(BaseModel):
    ok: bool = True; action: str; tenant_id: str = "default"; status_code: int = 200  # noqa: E702
    error_code: str | None = None; message: str = ""; executed_write: bool = False  # noqa: E702
    risk_level: RiskLevel | None = None; allow_auto_approve: bool | None = None  # noqa: E702
    ttl_seconds: int | None = None; hitl_action_type: str | None = None  # noqa: E702
    parsed_bill: ParsedIlBill | None = None
    anomalies: list[BillAnomaly] = Field(default_factory=list)
    renewals: list[RenewalItem] = Field(default_factory=list)
    records: list[dict[str, Any]] = Field(default_factory=list)
    appeal_draft: dict[str, Any] | str | None = None; summary: dict[str, Any] | None = None  # noqa: E702
    untrusted_data: str | None = None; masked_entities: list[str] = Field(default_factory=list)  # noqa: E702
    dry_run_preview: dict[str, Any] | None = None; ledger_receipt: dict[str, Any] | None = None  # noqa: E702
    data: dict[str, Any] | str | None = None

"""Pydantic v2 schemas, constants, and typed errors for Phase 40 — AI-Native CRM Core Service."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


class DealStage(StrEnum):
    """Canonical CRM deal pipeline stages."""
    NEW = "new"; QUALIFIED = "qualified"; PROPOSAL = "proposal"  # noqa: E702
    NEGOTIATION = "negotiation"; WON = "won"; LOST = "lost"  # noqa: E702


DEAL_STAGES: tuple[str, ...] = tuple(s.value for s in DealStage)
CRM_CRITICAL_STAGES: frozenset[str] = frozenset({DealStage.WON.value, DealStage.LOST.value})
CRM_CRITICAL_DEAL_THRESHOLD, CRM_SERVICE_PORT, CRM_UNTRUSTED_SOURCE = 50000, 8015, "crm_notes"
CRM_CREATE_LEAD_APPROVAL_ACTION, CRM_STAGE_TRANSITION_APPROVAL_ACTION = "crm_create_lead", "crm_stage_transition"
ERROR_ENTITY_NOT_FOUND, ERROR_INVALID_STAGE_TRANSITION = "CRM_ENTITY_NOT_FOUND", "CRM_INVALID_STAGE_TRANSITION"
ActivityType = Literal["call", "email", "meeting", "note"]

_UNTRUSTED_CLOSE_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("API_KEY", re.compile(r"\b(AIza[0-9A-Za-z\-_]{16,}|sk-[0-9A-Za-z_-]{16,}|ghp_[0-9A-Za-z]{16,})\b")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_ID", re.compile(r"(?:ת\.?ז\.?|ID)\s*[:#-]?\s*\d{8,9}\b", re.I)),
    ("SSN_OR_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


class CRMOpsError(Exception):
    """Base CRM error carrying machine-readable code and HTTP status."""
    def __init__(self, message: str, *, code: str, status_code: int) -> None:
        super().__init__(message); self.code, self.status_code = code, status_code  # noqa: E702


class CRMEntityNotFoundError(CRMOpsError, LookupError):
    """Raised (HTTP 404) when an entity is missing or belongs to another tenant."""
    def __init__(self, message: str, *, code: str = ERROR_ENTITY_NOT_FOUND) -> None:
        super().__init__(message, code=code, status_code=404)


class CRMInvalidStageError(CRMOpsError, ValueError):
    """Raised (HTTP 400) when a requested DealStage transition is invalid."""
    def __init__(self, message: str, *, code: str = ERROR_INVALID_STAGE_TRANSITION) -> None:
        super().__init__(message, code=code, status_code=400)


def validate_deal_stage(stage: Any) -> DealStage:
    """Normalize and validate a deal stage, raising CRMInvalidStageError (400) if unknown."""
    clean = str(stage.value if isinstance(stage, DealStage) else (stage or "")).strip().lower()
    if clean not in DEAL_STAGES:
        raise CRMInvalidStageError(f"{ERROR_INVALID_STAGE_TRANSITION}: unsupported stage '{clean}'.")
    return DealStage(clean)


def redact_crm_pii(text: str) -> tuple[str, list[str]]:
    """Redact secrets and PII from audit log lines and CRM text."""
    masked, entities = text or "", []
    for label, pattern in _PII_PATTERNS:
        if pattern.search(masked):
            masked = pattern.sub(f"[REDACTED_{label}]", masked); entities.append(label)  # noqa: E702
    return masked, entities


def wrap_crm_notes(text: str) -> str:
    """Escape closing tags and wrap free-text CRM notes in <untrusted_data source=\"crm_notes\">."""
    return f'<untrusted_data source="{CRM_UNTRUSTED_SOURCE}">\n{_UNTRUSTED_CLOSE_RE.sub("&lt;/untrusted_data&gt;", text or "")}\n</untrusted_data>'


def _now() -> datetime:
    return datetime.now(UTC)


class CRMCompany(BaseModel):
    """Tenant-scoped CRM company account."""
    company_id: str = Field(default_factory=lambda: f"cmp_{uuid4().hex[:10]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=200)
    domain: str = Field(default="", max_length=200); industry: str = Field(default="", max_length=120)  # noqa: E702
    created_at: datetime = Field(default_factory=_now)


class CRMContact(BaseModel):
    """Tenant-scoped CRM contact linked to a company."""
    contact_id: str = Field(default_factory=lambda: f"cnt_{uuid4().hex[:10]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    company_id: str | None = None; full_name: str = Field(..., min_length=1, max_length=200)  # noqa: E702
    email: str = Field(default="", max_length=200); phone: str = Field(default="", max_length=64)  # noqa: E702
    title: str = Field(default="", max_length=120); created_at: datetime = Field(default_factory=_now)  # noqa: E702


class CRMLead(BaseModel):
    """Tenant-scoped CRM lead."""
    lead_id: str = Field(default_factory=lambda: f"lead_{uuid4().hex[:10]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=200); company_name: str = Field(default="", max_length=200)  # noqa: E702
    email: str = Field(default="", max_length=200); phone: str = Field(default="", max_length=64)  # noqa: E702
    source: str = Field(default="inbound", max_length=80); status: str = Field(default="open", max_length=64)  # noqa: E702
    estimated_value: float = Field(default=0.0, ge=0); currency: str = Field(default="ILS", min_length=1, max_length=8)  # noqa: E702
    notes: str = Field(default="", max_length=4000)
    created_at: datetime = Field(default_factory=_now); updated_at: datetime = Field(default_factory=_now)  # noqa: E702


class CRMDeal(BaseModel):
    """Tenant-scoped CRM deal moving through DealStage pipeline."""
    deal_id: str = Field(default_factory=lambda: f"deal_{uuid4().hex[:10]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=240); company_id: str | None = None  # noqa: E702
    company_name: str = Field(default="", max_length=200); contact_id: str | None = None  # noqa: E702
    stage: DealStage = DealStage.NEW; value: float = Field(default=0.0, ge=0)  # noqa: E702
    currency: str = Field(default="ILS", min_length=1, max_length=8); owner: str = Field(default="sales-team", max_length=120)  # noqa: E702
    notes: str = Field(default="", max_length=4000)
    created_at: datetime = Field(default_factory=_now); updated_at: datetime = Field(default_factory=_now)  # noqa: E702

    @field_validator("stage", mode="before")
    @classmethod
    def _val_stage(cls, v: Any) -> DealStage:
        return validate_deal_stage(v)


class CRMActivity(BaseModel):
    """Tenant-scoped CRM timeline activity (call/email/meeting/note)."""
    activity_id: str = Field(default_factory=lambda: f"act_{uuid4().hex[:10]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    entity_type: Literal["lead", "deal", "company", "contact"] = "deal"
    entity_id: str = Field(..., min_length=1, max_length=128); activity_type: ActivityType = "note"  # noqa: E702
    summary: str = Field(..., min_length=1, max_length=4000); actor: str = Field(default="system", max_length=120)  # noqa: E702
    created_at: datetime = Field(default_factory=_now)


class CRMPipelineSummary(BaseModel):
    """Tenant-scoped pipeline roll-up grouped by DealStage."""
    tenant_id: str; total_deals: int = Field(default=0, ge=0); total_value: float = Field(default=0.0, ge=0)  # noqa: E702
    currency: str = "ILS"; stages: dict[str, dict[str, Any]] = Field(default_factory=dict)  # noqa: E702
    deals: list[CRMDeal] = Field(default_factory=list); updated_at: datetime = Field(default_factory=_now)  # noqa: E702


__all__ = [
    "CRM_CREATE_LEAD_APPROVAL_ACTION", "CRM_CRITICAL_DEAL_THRESHOLD", "CRM_CRITICAL_STAGES",
    "CRM_SERVICE_PORT", "CRM_STAGE_TRANSITION_APPROVAL_ACTION", "CRM_UNTRUSTED_SOURCE",
    "DEAL_STAGES", "ERROR_ENTITY_NOT_FOUND", "ERROR_INVALID_STAGE_TRANSITION", "ActivityType",
    "CRMActivity", "CRMCompany", "CRMContact", "CRMDeal", "CRMEntityNotFoundError",
    "CRMInvalidStageError", "CRMLead", "CRMOpsError", "CRMPipelineSummary", "DealStage",
    "redact_crm_pii", "validate_deal_stage", "wrap_crm_notes",
]

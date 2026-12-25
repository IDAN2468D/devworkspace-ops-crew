"""Phase 34A shared Pydantic schemas for Contract Legal Redline Agent (#38, MCP #76)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

LEGAL_DISCLAIMER_HE = (
    "הערה: ניתוח זה הינו אוטומטי ומבוסס בינה מלאכותית בלבד, "
    "ואינו מהווה ייעוץ משפטי מוסמך או תחליף לעורך דין."
)

ContractClauseCategory = Literal[
    "auto_renewal",
    "exit_penalty",
    "non_compete",
    "unilateral_change",
    "unlimited_liability",
    "deposit_trap",
]
ContractRiskSeverity = Literal["low", "medium", "high", "critical"]


class ContractClauseFinding(BaseModel):
    category: ContractClauseCategory
    severity: ContractRiskSeverity
    title_he: str
    excerpt: str = Field(..., max_length=320)
    risk_explanation_he: str
    suggested_counter_he: str
    suggested_counter_en: str = ""
    weight: int = Field(default=20, ge=0, le=100)


class ContractAuditRequest(BaseModel):
    contract_text: str = Field(..., min_length=1, max_length=50000)
    contract_title: str = Field(default="Untitled Contract", max_length=160)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    language: Literal["auto", "he", "en"] = "auto"


class ContractAuditReport(BaseModel):
    contract_title: str
    tenant_id: str = "default"
    risk_score: int = Field(..., ge=0, le=100)
    risk_level: ContractRiskSeverity
    findings: list[ContractClauseFinding] = Field(default_factory=list)
    renewal_deadlines: list[str] = Field(default_factory=list)
    isolated_excerpt: str = ""
    summary_he: str = ""
    read_only: bool = True
    disclaimer: str = LEGAL_DISCLAIMER_HE


class ContractRenewalReminderRequest(BaseModel):
    contract_title: str = Field(..., min_length=1, max_length=160)
    deadline_date: str = Field(..., min_length=4, max_length=40)
    notice_days_before: int = Field(default=30, ge=1, le=365)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    notes: str = Field(default="", max_length=500)


__all__ = [
    "LEGAL_DISCLAIMER_HE",
    "ContractAuditReport",
    "ContractAuditRequest",
    "ContractClauseCategory",
    "ContractClauseFinding",
    "ContractRenewalReminderRequest",
]

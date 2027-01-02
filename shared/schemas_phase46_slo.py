"""Pydantic v2 schemas, constants, and typed errors for Phase 46 — Incident SLO & Postmortem Ops."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_WINDOW_HOURS, MAX_EVENTS, MAX_EVIDENCE_BYTES = 168, 50, 32768
FAST_BURN_THRESHOLD, SLOW_BURN_THRESHOLD = 14.4, 6.0
SLO_UNTRUSTED_SOURCE = "incident_evidence"
POSTMORTEM_DISCLAIMER = "Draft — requires human SRE review before publication"

SLO_INVALID_INPUT, SLO_WINDOW_EXCEEDED, SLO_DOC_TOO_LARGE = "SLO_INVALID_INPUT", "SLO_WINDOW_EXCEEDED", "SLO_DOC_TOO_LARGE"
SLO_NOT_FOUND, SLO_BUDGET_POLICY_DENIED, FORBIDDEN = "SLO_NOT_FOUND", "SLO_BUDGET_POLICY_DENIED", "FORBIDDEN"
SLO_ACTION_ITEM, SLO_FREEZE_DEPLOYS, SLO_RESOLVE_INCIDENT = "slo_create_action_item", "slo_freeze_deployments", "slo_resolve_incident"

SLO_ERROR_STATUS: dict[str, int] = {
    SLO_INVALID_INPUT: 400, SLO_WINDOW_EXCEEDED: 400, SLO_DOC_TOO_LARGE: 413,
    SLO_NOT_FOUND: 404, SLO_BUDGET_POLICY_DENIED: 403, FORBIDDEN: 403,
}
SLO_READ_ACTIONS: frozenset[str] = frozenset({"status", "burn", "timeline", "draft_postmortem"})
SLO_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_action_item", "propose_freeze_deploys", "propose_resolve_incident"})
SLO_ALLOWED_ACTIONS: frozenset[str] = SLO_READ_ACTIONS | SLO_WRITE_ACTIONS
FORBIDDEN_SLO_ACTIONS: frozenset[str] = frozenset({"disable_alerting", "wipe_timeline", "override_error_budget", "force_resolve"})

SLOActionLiteral = Literal["status", "burn", "timeline", "draft_postmortem", "propose_action_item", "propose_freeze_deploys", "propose_resolve_incident"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
AlertTier = Literal["none", "slow", "fast"]
_CLOSE_TAG_RE = re.compile(r"<\s*/\s*untrusted_data\b[^>]*>?", re.IGNORECASE)


class SLOPostmortemAction(StrEnum):
    STATUS = "status"
    BURN = "burn"
    TIMELINE = "timeline"
    DRAFT_POSTMORTEM = "draft_postmortem"
    PROPOSE_ACTION_ITEM = "propose_action_item"
    PROPOSE_FREEZE_DEPLOYS = "propose_freeze_deploys"
    PROPOSE_RESOLVE_INCIDENT = "propose_resolve_incident"


class SLOPostmortemError(Exception):
    """Typed Phase 46 error carrying machine-readable code and HTTP status."""

    def __init__(self, message: str, *, code: str = SLO_INVALID_INPUT, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code if status_code is not None else SLO_ERROR_STATUS.get(code, 400)


def wrap_untrusted_evidence(text: str, source: str = SLO_UNTRUSTED_SOURCE) -> str:
    """Strip NUL/CRLF, neutralize closing tags, and wrap text in <untrusted_data>."""
    cleaned = (text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CLOSE_TAG_RE.sub("[ESCAPED_UNTRUSTED_CLOSE]", cleaned)
    return f'<untrusted_data source="{source}">\n{cleaned}\n</untrusted_data>'


class SLOBurnSnapshot(BaseModel):
    model_config = ConfigDict(extra="ignore")
    service: str; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    slo_target_pct: float = Field(default=99.9, ge=0.0, le=100.0); availability_pct: float = Field(default=100.0, ge=0.0, le=100.0)  # noqa: E702
    error_budget_remaining_pct: float = Field(default=100.0, ge=0.0, le=100.0); window_hours: int = Field(default=1, ge=1, le=MAX_WINDOW_HOURS)  # noqa: E702
    burn_rate_5m: float = Field(default=0.0, ge=0.0); burn_rate_1h: float = Field(default=0.0, ge=0.0)  # noqa: E702
    burn_rate_30m: float = Field(default=0.0, ge=0.0); burn_rate_6h: float = Field(default=0.0, ge=0.0)  # noqa: E702
    burn_rate: float = Field(default=0.0, ge=0.0); alert_tier: AlertTier = "none"  # noqa: E702
    exhaustion_hours: float | None = None; updated_at: str = ""  # noqa: E702


class IncidentTimelineEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    event_id: str; incident_id: str; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    ts: str; kind: str = "note"; actor: str = "system"; summary: str = ""  # noqa: E702
    untrusted_data: str = ""; masked_entities: list[str] = Field(default_factory=list)  # noqa: E702


class ActionItemDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action_item_id: str = ""; incident_id: str; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    title: str; owner: str = "sre-oncall"; priority: Literal["low", "medium", "high", "critical"] = "medium"  # noqa: E702
    due_days: int = Field(default=7, ge=1, le=90); status: str = "proposed"; created_at: str = ""  # noqa: E702


class PostmortemDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")
    postmortem_id: str; incident_id: str; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    service: str; severity: str = "sev2"; summary: str; root_cause_hypothesis: str  # noqa: E702
    contributing_factors: list[str] = Field(default_factory=list); timeline_events: list[IncidentTimelineEvent] = Field(default_factory=list)  # noqa: E702
    burn_snapshot: SLOBurnSnapshot | None = None; action_items: list[ActionItemDraft] = Field(default_factory=list)  # noqa: E702
    untrusted_data: str = ""; masked_entities: list[str] = Field(default_factory=list)  # noqa: E702
    disclaimer: str = POSTMORTEM_DISCLAIMER; generated_at: str = ""  # noqa: E702


class SLOPostmortemRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: SLOPostmortemAction | SLOActionLiteral = SLOPostmortemAction.STATUS
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    role: str = Field(default="viewer", max_length=32)
    caller_role: str | None = Field(default=None, max_length=32)
    service: str = Field(default="", max_length=128)
    incident_id: str = Field(default="", max_length=128)
    window_hours: int = Field(default=1, ge=1)
    limit_events: int = Field(default=MAX_EVENTS, ge=1, le=MAX_EVENTS)
    evidence_text: str = ""
    title: str = Field(default="", max_length=256)
    owner: str = Field(default="sre-oncall", max_length=128)
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    reason: str = Field(default="", max_length=512)

    @property
    def effective_role(self) -> str:
        """Return caller_role when provided, otherwise role, defaulting to viewer."""
        return (self.caller_role or self.role or "viewer").strip().lower()

    @field_validator("evidence_text")
    @classmethod
    def _check_evidence_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_EVIDENCE_BYTES:
            raise ValueError(f"{SLO_DOC_TOO_LARGE}: evidence_text exceeds {MAX_EVIDENCE_BYTES} UTF-8 bytes.")
        return value

    @field_validator("window_hours")
    @classmethod
    def _check_window_hours(cls, value: int) -> int:
        if value > MAX_WINDOW_HOURS:
            raise ValueError(f"{SLO_WINDOW_EXCEEDED}: window_hours {value} exceeds MAX_WINDOW_HOURS={MAX_WINDOW_HOURS}.")
        return value


class SLOPostmortemResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; action: str; tenant_id: str = "default"; status_code: int = 200  # noqa: E702
    error_code: str | None = None; message: str = ""; executed_write: bool = False  # noqa: E702
    risk_level: RiskLevel | None = None; allow_auto_approve: bool | None = None  # noqa: E702
    ttl_seconds: int | None = None; hitl_action_type: str | None = None  # noqa: E702
    burn_snapshot: SLOBurnSnapshot | None = None; burn_snapshots: list[SLOBurnSnapshot] = Field(default_factory=list)  # noqa: E702
    incident: dict[str, Any] | None = None; incidents: list[dict[str, Any]] = Field(default_factory=list)  # noqa: E702
    timeline_events: list[IncidentTimelineEvent] = Field(default_factory=list); action_items: list[ActionItemDraft] = Field(default_factory=list)  # noqa: E702
    postmortem: PostmortemDraft | None = None; untrusted_data: str | None = None  # noqa: E702
    masked_entities: list[str] = Field(default_factory=list); dry_run_preview: dict[str, Any] | None = None  # noqa: E702
    ledger_receipt: dict[str, Any] | None = None; disclaimer: str = POSTMORTEM_DISCLAIMER; data: dict[str, Any] | None = None  # noqa: E702

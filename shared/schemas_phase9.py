"""Phase 9 Pydantic v2 contracts for Finance Intelligence and Autonomous Platform."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field


class MarketQuote(BaseModel):
    """Normalized market quote from Tiingo MCP or in-memory fallback."""

    symbol: str = Field(..., min_length=1)
    asset_type: Literal["stock", "fx", "crypto"]
    price: float = Field(..., ge=0.0)
    change_pct_24h: float
    currency: str = "USD"
    source: Literal["tiingo_mcp", "in_memory_fallback"] = "in_memory_fallback"
    as_of: datetime = Field(default_factory=lambda: datetime.now(UTC))
    threshold_pct: float | None = None
    threshold_breached: bool = False
    tenant_id: str = "default"


class CashflowVarianceReport(BaseModel):
    """Monthly/weekly expense variance and duplicate subscription analysis."""

    period: str = Field(..., min_length=1)
    total_spend_ils: float = Field(..., ge=0.0)
    baseline_ils: float = Field(..., ge=0.0)
    variance_pct: float
    flagged_subscriptions: list[str] = Field(default_factory=list)
    recommended_action: str
    category_breakdown: dict[str, float] = Field(default_factory=dict)
    source: Literal["coupler_mcp", "in_memory_fallback"] = "in_memory_fallback"
    tenant_id: str = "default"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class HitlFeedbackDistillation(BaseModel):
    """Distilled learning proposal produced from a rejected or edited HITL action."""

    action_id: str = Field(..., min_length=1)
    agent_name: str = Field(..., min_length=1)
    decision: Literal["rejected", "edited"]
    user_reason: str
    proposed_rule: str
    eval_candidate_id: str = Field(..., min_length=1)
    requires_hitl_approval: bool = True
    action_type: str = ""
    domain: str = "ops"
    tenant_id: str = "default"
    replay_summary: str | None = None
    distilled_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class VoiceBriefingPayload(BaseModel):
    """Unified Hebrew morning voice briefing payload published to notification-service."""

    date_iso: str = Field(..., min_length=1)
    weather_summary_he: str
    calendar_count: int = Field(..., ge=0)
    open_prs_count: int = Field(..., ge=0)
    usd_ils_rate: float = Field(..., gt=0.0)
    pending_hitl_count: int = Field(..., ge=0)
    script_he: str = Field(..., min_length=1)
    tenant_id: str = "default"
    chat_id: str | None = None
    locale: str = "he-IL"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OpsRestartRequest(BaseModel):
    """HITL CRITICAL request payload for restarting a canonical platform service."""

    service_name: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    requested_by: str = Field(..., min_length=1)
    tenant_id: str = "default"
    dry_run_preview: str = ""
    role: str = "admin"
    control_mode: Literal["mock", "docker", "k8s"] = "mock"
    rollback_plan: str = (
        "Roll back or re-deploy previous healthy service revision if healthcheck fails"
    )


class OpsControlCommand(BaseModel):
    """Parsed mobile Telegram /ops control command."""

    subcommand: Literal["status", "cost", "market", "restart"]
    target_service: str | None = None
    requested_by: str = "telegram"
    role: str = "viewer"
    tenant_id: str = "default"


__all__ = [
    "CashflowVarianceReport",
    "HitlFeedbackDistillation",
    "MarketQuote",
    "OpsControlCommand",
    "OpsRestartRequest",
    "VoiceBriefingPayload",
]

"""Phase 35C shared Pydantic schemas for SaaS Billing & Entitlements (:8014, MCP #80)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

PlanTier = Literal["free", "pro", "enterprise"]
BillingStatus = Literal["active", "past_due", "canceled"]

PLAN_QUOTAS: dict[PlanTier, dict[str, int]] = {
    "free": {"mcp_call_limit": 100, "token_limit": 100_000},
    "pro": {"mcp_call_limit": 5_000, "token_limit": 2_000_000},
    "enterprise": {"mcp_call_limit": 100_000, "token_limit": 50_000_000},
}


class TenantEntitlement(BaseModel):
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    plan_tier: PlanTier = "free"
    mcp_call_limit: int = Field(default=100, ge=0)
    token_limit: int = Field(default=100_000, ge=0)
    mcp_calls_used: int = Field(default=0, ge=0)
    tokens_used: int = Field(default=0, ge=0)
    period: str = ""
    status: BillingStatus = "active"
    updated_at: str = ""


class QuotaCheckRequest(BaseModel):
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    mcp_calls: int = Field(default=1, ge=0, le=100_000)
    tokens: int = Field(default=0, ge=0, le=100_000_000)


class QuotaCheckResponse(BaseModel):
    tenant_id: str = "default"
    plan_tier: PlanTier = "free"
    allowed: bool = True
    status_code: int = 200
    error_code: str | None = None
    mcp_calls_used: int = Field(default=0, ge=0)
    mcp_call_limit: int = Field(default=100, ge=0)
    tokens_used: int = Field(default=0, ge=0)
    token_limit: int = Field(default=100_000, ge=0)
    remaining_calls: int = Field(default=0, ge=0)


class BillingWebhookEvent(BaseModel):
    event_id: str = Field(..., min_length=1, max_length=128)
    event_type: str = Field(..., min_length=1, max_length=80)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    plan_tier: PlanTier | None = None
    amount_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    provider: str = Field(default="stripe", max_length=40)
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class BillingWebhookResult(BaseModel):
    ok: bool = True
    event_id: str
    event_type: str
    tenant_id: str = "default"
    duplicate: bool = False
    applied_plan: PlanTier | None = None
    status_code: int = 200
    error_code: str | None = None


class PlanOverrideDraftRequest(BaseModel):
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    target_plan: PlanTier
    reason: str = Field(default="", max_length=500)
    requested_by: str = Field(default="", max_length=120)


__all__ = [
    "PLAN_QUOTAS",
    "BillingStatus",
    "BillingWebhookEvent",
    "BillingWebhookResult",
    "PlanOverrideDraftRequest",
    "PlanTier",
    "QuotaCheckRequest",
    "QuotaCheckResponse",
    "TenantEntitlement",
]

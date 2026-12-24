"""Phase 26 shared schemas for hands-free voice macros and HITL decisions."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
HitlDecision = Literal["approve", "reject"]
MacroDispatchAction = Literal["preview", "execute"]


class VoiceMacroDispatchRequest(BaseModel):
    """Request to preview or execute a context macro from a voice session."""

    macro_name: str = Field(..., min_length=1, max_length=64)
    action: MacroDispatchAction = "preview"
    confirmed: bool = False
    role: str = "operator"
    tenant_id: str = "default"
    confirmation_code: str = ""
    requested_by: str = "voice_agent"


class VoiceMacroDispatchResult(BaseModel):
    """Structured outcome of a voice macro preview or confirmed execution."""

    ok: bool
    status: str
    macro_name: str
    action: MacroDispatchAction = "preview"
    dry_run: bool = True
    requires_confirmation: bool = False
    risk_level: RiskLevel = "MEDIUM"
    voice_readback_he: str = ""
    steps: list[dict[str, Any]] = Field(default_factory=list)
    error_code: str = ""
    event_published: bool = False


class VoiceHitlDecisionRequest(BaseModel):
    """Request to approve or reject a pending HITL action by voice."""

    action_id: str = Field(..., min_length=1, max_length=128)
    decision: HitlDecision
    risk_level: RiskLevel = "HIGH"
    confirmed: bool = False
    role: str = "developer"
    confirmation_code: str = ""
    tenant_id: str = "default"
    summary: str = ""


class VoiceHitlDecisionResult(BaseModel):
    """Structured outcome of a voice HITL decision guard evaluation."""

    ok: bool
    status: str
    action_id: str
    decision: HitlDecision
    risk_level: RiskLevel
    requires_confirmation: bool = False
    voice_readback_he: str = ""
    error_code: str = ""
    event_published: bool = False

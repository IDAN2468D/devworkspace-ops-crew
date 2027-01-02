"""Pydantic v2 schemas, error codes, and helpers for Phase 48B (oref-alerts-v4b)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas_phase39_k8s import ERROR_RESOURCE_DENIED as K8S_RESOURCE_DENIED
from shared.schemas_phase48a_oref import (  # noqa: F401
    FORBIDDEN,
    OREF_V4_DISCLAIMER,
    OREF_V4_ERROR_STATUS,
    OREF_V4_INVALID_INPUT,
    OREF_V4_OFFICIAL_URL,
    OREF_V4_TENANT_REQUIRED,
    OREF_V4_UNTRUSTED_SOURCE,
    OREF_V4_UPSTREAM_UNAVAILABLE,
    OrefV4Error,
    RiskLevel,
    mask_chat_id,
    mask_pii_dict,
    mask_pii_text,
    mask_user_id,
    utc_now_iso,
    wrap_untrusted_oref_v4a,
)

OREF_V4_PRESET_NOT_FOUND = "OREF_V4_PRESET_NOT_FOUND"
OREF_V4B_ERROR_STATUS: dict[str, int] = {
    **OREF_V4_ERROR_STATUS,
    OREF_V4_PRESET_NOT_FOUND: 404,
    K8S_RESOURCE_DENIED: 403,
}

OREF_FAMILY_BROADCAST_ACTION = "oref_family_broadcast"
OREF_FAMILY_ESCALATE_ACTION = "oref_family_escalate"
OREF_CONTINUITY_TAG_SLO_ACTION = "oref_continuity_tag_slo"
OREF_CONTINUITY_AUTORESPONDER_ACTION = "oref_continuity_autoresponder"
OREF_CONTINUITY_FREEZE_K8S_ACTION = "oref_continuity_freeze_k8s"
MCP_BROKER_REGISTER_ACTION = "mcp_broker_register_server"

OREF_V4B_RECOMMENDED_FALLBACK: tuple[str, ...] = ("telegram_dm", "email", "voice_pwa")
OREF_V4B_DEFAULT_ESCALATION_MINUTES = 10

FamilyAction = Literal["escalation_status", "fallback_plan", "propose_calm_broadcast", "propose_escalation"]
ContinuityAction = Literal[
    "continuity_status", "pc_power_status", "propose_k8s_freeze", "propose_slo_tag", "propose_autoresponder",
]

OREF_FAMILY_READ_ACTIONS: frozenset[str] = frozenset({"escalation_status", "fallback_plan"})
OREF_FAMILY_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_calm_broadcast", "propose_escalation"})
OREF_CONTINUITY_READ_ACTIONS: frozenset[str] = frozenset({"continuity_status", "pc_power_status"})
OREF_CONTINUITY_WRITE_ACTIONS: frozenset[str] = frozenset({
    "propose_k8s_freeze", "propose_slo_tag", "propose_autoresponder",
})


def mask_identifier_tail(value: str | int | None, keep: int = 4) -> str:
    """Mask an identifier preserving at most the trailing `keep` characters (e.g. ****1234)."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if keep <= 0 or len(raw) <= keep:
        return "*" * max(keep, 4)
    return f"****{raw[-keep:]}"


class OrefFamilyMemberStatus(BaseModel):
    model_config = ConfigDict(extra="ignore")
    member_masked: str; channel: str = "telegram_dm"; status: str = "pending"  # noqa: E702
    elapsed_minutes: float = Field(default=0.0, ge=0.0)


class OrefFamilyCommRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: FamilyAction = "escalation_status"; session_id: str = Field(default="", max_length=64)  # noqa: E702
    tenant_id: str = Field(default="default", max_length=128); escalation_minutes: int = Field(default=10, ge=1, le=240)  # noqa: E702
    message_text: str = Field(default="", max_length=512); caller_role: str = Field(default="viewer", max_length=32)  # noqa: E702


class OrefFamilyCommResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; action: str; tenant_id: str = ""; status_code: int = 200; error_code: str | None = None  # noqa: E702
    read_only: bool = True; executed_write: bool = False; session_id: str = ""  # noqa: E702
    escalation_due: bool = False; pending_members: list[dict[str, Any]] = Field(default_factory=list)  # noqa: E702
    recommended_fallback: list[str] = Field(default_factory=lambda: list(OREF_V4B_RECOMMENDED_FALLBACK))
    message: str = ""; risk_level: RiskLevel | None = None; ttl_seconds: int | None = None  # noqa: E702
    hitl_action_type: str | None = None; allow_auto_approve: bool | None = None  # noqa: E702
    dry_run_preview: dict[str, Any] | None = None; untrusted_data: str = ""  # noqa: E702
    safety_disclaimer: str = OREF_V4_DISCLAIMER


class OrefContinuityRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: ContinuityAction = "continuity_status"; tenant_id: str = Field(default="default", max_length=128)  # noqa: E702
    namespace: str = Field(default="default", max_length=128); deployment: str = Field(default="", max_length=128)  # noqa: E702
    service: str = Field(default="", max_length=128); incident_id: str = Field(default="", max_length=128)  # noqa: E702
    reason: str = Field(default="", max_length=512); caller_role: str = Field(default="viewer", max_length=32)  # noqa: E702


class OrefContinuityResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; action: str; tenant_id: str = ""; status_code: int = 200; error_code: str | None = None  # noqa: E702
    read_only: bool = True; executed_write: bool = False; mode: str = "offline_fallback"  # noqa: E702
    ups_status: str | None = None; recommended_action: str | None = None  # noqa: E702
    checks: dict[str, Any] = Field(default_factory=dict); message: str = ""  # noqa: E702
    risk_level: RiskLevel | None = None; ttl_seconds: int | None = None  # noqa: E702
    hitl_action_type: str | None = None; allow_auto_approve: bool | None = None  # noqa: E702
    dry_run_preview: dict[str, Any] | None = None; untrusted_data: str = ""  # noqa: E702
    safety_disclaimer: str = OREF_V4_DISCLAIMER


class OrefFederationPreset(BaseModel):
    model_config = ConfigDict(extra="ignore")
    preset_id: str; name: str; repo_url: str; data_repo_url: str | None = None  # noqa: E702
    upstream_transport: str; broker_transport: str = "streamable_http"; read_only: bool = True  # noqa: E702
    summary_he: str; capabilities: list[str] = Field(default_factory=list)  # noqa: E702


class OrefFederationProposalResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; preset_id: str = ""; tenant_id: str = ""; status_code: int = 200  # noqa: E702
    error_code: str | None = None; read_only: bool = True; executed_write: bool = False  # noqa: E702
    message: str = "pending_hitl"; hitl_action_type: str = MCP_BROKER_REGISTER_ACTION  # noqa: E702
    risk_level: RiskLevel = "CRITICAL"; ttl_seconds: int = 600; allow_auto_approve: bool = False  # noqa: E702
    endpoint_url: str | None = None; preset: dict[str, Any] | None = None  # noqa: E702
    dry_run_preview: dict[str, Any] | None = None; untrusted_data: str = ""  # noqa: E702
    safety_disclaimer: str = OREF_V4_DISCLAIMER

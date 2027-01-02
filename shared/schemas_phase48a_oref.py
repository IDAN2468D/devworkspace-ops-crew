"""Pydantic v2 schemas, error codes, and security helpers for Phase 48A (oref-alerts-v4a)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas_phase45_oref import FORBIDDEN, SAFETY_DISCLAIMER, mask_chat_id  # noqa: F401

OREF_V4_INVALID_INPUT, OREF_V4_WINDOW_EXCEEDED = "OREF_V4_INVALID_INPUT", "OREF_V4_WINDOW_EXCEEDED"
OREF_V4_TENANT_REQUIRED, OREF_V4_UPSTREAM_UNAVAILABLE = "OREF_V4_TENANT_REQUIRED", "OREF_V4_UPSTREAM_UNAVAILABLE"
OREF_V4_ERROR_STATUS: dict[str, int] = {
    OREF_V4_INVALID_INPUT: 400, OREF_V4_WINDOW_EXCEEDED: 400,
    OREF_V4_TENANT_REQUIRED: 400, FORBIDDEN: 403, OREF_V4_UPSTREAM_UNAVAILABLE: 503,
}

OREF_V4_UNTRUSTED_SOURCE = "oref_v4a"
OREF_V4_OFFICIAL_URL = "https://www.oref.org.il"
OREF_V4_DISCLAIMER = f"{SAFETY_DISCLAIMER} | מקור רשמי: {OREF_V4_OFFICIAL_URL}"

OREF_POLICY_MEETING_SHIFT_ACTION = "oref_policy_meeting_shift"
OREF_KIT_MUTATE_ACTION, OREF_SHELTER_REPORT_ACTION = "oref_kit_mutate", "oref_shelter_report"
MAX_INTEL_DAYS, MAX_INTEL_LIMIT, DEFAULT_CLUSTER_WINDOW_SECONDS = 90, 500, 180

ActivityLevel = Literal["full", "partial", "limited", "essential"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
PolicyAction = Literal["get_policy", "diff_policy", "check_calendar_conflicts", "propose_meeting_shift"]
ReadinessAction = Literal["kit_summary", "kit_expiring", "find_accessible_shelters", "propose_kit_update", "propose_shelter_report"]
IntelAction = Literal["barrage_clusters", "recovery_stats", "safe_windows", "weekly_digest"]

OREF_POLICY_READ_ACTIONS: frozenset[str] = frozenset({"get_policy", "diff_policy", "check_calendar_conflicts"})
OREF_POLICY_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_meeting_shift"})
OREF_READINESS_READ_ACTIONS: frozenset[str] = frozenset({"kit_summary", "kit_expiring", "find_accessible_shelters"})
OREF_READINESS_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_kit_update", "propose_shelter_report"})
OREF_INTEL_READ_ACTIONS: frozenset[str] = frozenset({"barrage_clusters", "recovery_stats", "safe_windows", "weekly_digest"})

_CLOSE_TAG_RE = re.compile(r"<\s*/\s*untrusted_data\b[^>]*>?", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?972[-\s]?|0)(?:5\d|[23489])[-\s]?\d{3}[-\s]?\d{4}(?!\w)")
_ID_KV_RE = re.compile(r"\b(chat_id|user_id)\s*[:=]\s*['\"]?([A-Za-z0-9_-]+)['\"]?", re.IGNORECASE)
_PII_KEYS: frozenset[str] = frozenset({"phone", "email", "chat_id", "user_id", "reporter_phone", "reporter_email"})


class OrefV4Error(Exception):
    """Typed Phase 48A error carrying machine-readable error_code and HTTP status."""

    def __init__(self, message: str, *, code: str = OREF_V4_INVALID_INPUT, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code if status_code is not None else OREF_V4_ERROR_STATUS.get(code, 400)


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def wrap_untrusted_oref_v4a(content: str, source: str = OREF_V4_UNTRUSTED_SOURCE) -> str:
    """Neutralize closing tags/NULs and wrap payload inside <untrusted_data source="oref_v4a">."""
    safe_src = re.sub(r"[^a-zA-Z0-9_.:-]", "_", source or "") or OREF_V4_UNTRUSTED_SOURCE
    cleaned = (content or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _CLOSE_TAG_RE.sub("[ESCAPED_UNTRUSTED_CLOSE]", cleaned)
    return f'<untrusted_data source="{safe_src}">\n{cleaned}\n</untrusted_data>'


def mask_user_id(user_id: str | int | None) -> str:
    """Mask user identifier retaining at most trailing 3 characters."""
    raw = str(user_id or "").strip()
    return f"***{raw[-3:]}" if len(raw) > 3 else ("***" if raw else "")


def mask_pii_text(text: str | None) -> str:
    """Mask emails, Israeli phone numbers, and inline chat_id/user_id values."""
    if not text:
        return ""
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", _EMAIL_RE.sub("[REDACTED_EMAIL]", str(text)))

    def _mask_kv(match: re.Match[str]) -> str:
        key, val = match.group(1), match.group(2)
        return f"{key}={mask_chat_id(val) if key.lower() == 'chat_id' else mask_user_id(val)}"

    return _ID_KV_RE.sub(_mask_kv, masked)


def mask_pii_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Return shallow-masked copy concealing phone/email/chat_id/user_id fields."""
    out: dict[str, Any] = {}
    for k, v in payload.items():
        kl = k.lower()
        if kl in _PII_KEYS and v is not None:
            out[k] = mask_chat_id(v) if "chat_id" in kl else (mask_user_id(v) if "user_id" in kl else "[REDACTED]")
        else:
            out[k] = mask_pii_text(v) if isinstance(v, str) else v
    return out


class OrefPolicyGuidelines(BaseModel):
    model_config = ConfigDict(extra="ignore"); education: str; workplace: str; gatherings: str; gathering_limit: int = Field(ge=0)  # noqa: E702


class OrefPolicySnapshot(BaseModel):
    model_config = ConfigDict(extra="ignore"); district: str; region_code: str = ""; activity_level: ActivityLevel  # noqa: E702
    guidelines: OrefPolicyGuidelines; updated_at: str = Field(default_factory=utc_now_iso); source: str = "offline_fallback"  # noqa: E702


class OrefPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore"); action: PolicyAction = "get_policy"; district: str = Field(default="ראשון לציון", max_length=128)  # noqa: E702
    meeting_id: str = Field(default="", max_length=64); tenant_id: str = Field(default="default", max_length=128)  # noqa: E702
    caller_role: str = Field(default="viewer", max_length=32); reason: str = Field(default="", max_length=512)  # noqa: E702


class OrefPolicyResult(BaseModel):
    model_config = ConfigDict(extra="ignore"); ok: bool = True; action: str; status_code: int = 200; error_code: str | None = None  # noqa: E702
    read_only: bool = True; executed_write: bool = False; mode: str = "offline_fallback"  # noqa: E702
    district: str = ""; activity_level: ActivityLevel | None = None; guidelines: dict[str, Any] = Field(default_factory=dict)  # noqa: E702
    diff: dict[str, Any] | None = None; conflicts: list[dict[str, Any]] = Field(default_factory=list); message: str = ""  # noqa: E702
    risk_level: RiskLevel | None = None; hitl_action_type: str | None = None; allow_auto_approve: bool | None = None  # noqa: E702
    dry_run_preview: dict[str, Any] | None = None; untrusted_data: str = ""; safety_disclaimer: str = OREF_V4_DISCLAIMER  # noqa: E702


class OrefKitItem(BaseModel):
    model_config = ConfigDict(extra="ignore"); item_id: str = ""; tenant_id: str = Field(..., min_length=1, max_length=128)  # noqa: E702
    name: str = Field(..., min_length=1, max_length=128); category: str = Field(default="general", max_length=64)  # noqa: E702
    quantity: int = Field(default=1, ge=0, le=10000); expires_on: str | None = None; notes: str = Field(default="", max_length=256)  # noqa: E702


class OrefShelterReportRecord(BaseModel):
    model_config = ConfigDict(extra="ignore"); report_id: str = ""; tenant_id: str = Field(..., min_length=1, max_length=128)  # noqa: E702
    shelter_id: str = Field(..., min_length=1, max_length=128); status: str = Field(default="ok", max_length=64)  # noqa: E702
    note: str = Field(default="", max_length=256); reporter_masked: str = ""; created_at: str = Field(default_factory=utc_now_iso)  # noqa: E702


class OrefReadinessRequest(BaseModel):
    model_config = ConfigDict(extra="ignore"); action: ReadinessAction = "kit_summary"; tenant_id: str = Field(default="default", max_length=128)  # noqa: E702
    city: str = Field(default="ראשון לציון", max_length=128); accessible_only: bool = False; min_capacity: int = Field(default=0, ge=0, le=10000)  # noqa: E702
    shelter_id: str = Field(default="", max_length=128); item_name: str = Field(default="", max_length=128); quantity: int = Field(default=1, ge=0, le=10000)  # noqa: E702
    expires_on: str | None = None; status: str = Field(default="operational", max_length=64)  # noqa: E702
    note: str = Field(default="", max_length=256); caller_role: str = Field(default="viewer", max_length=32)  # noqa: E702


class OrefReadinessResult(BaseModel):
    model_config = ConfigDict(extra="ignore"); ok: bool = True; action: str; tenant_id: str = ""; status_code: int = 200; error_code: str | None = None  # noqa: E702
    read_only: bool = True; executed_write: bool = False; items: list[dict[str, Any]] = Field(default_factory=list)  # noqa: E702
    expiring: dict[str, list[dict[str, Any]]] | None = None; readiness_score: int | None = None  # noqa: E702
    shelters: list[dict[str, Any]] = Field(default_factory=list); message: str = ""; risk_level: RiskLevel | None = None  # noqa: E702
    hitl_action_type: str | None = None; allow_auto_approve: bool | None = None; dry_run_preview: dict[str, Any] | None = None  # noqa: E702
    untrusted_data: str = ""; safety_disclaimer: str = OREF_V4_DISCLAIMER  # noqa: E702


class OrefBarrageCluster(BaseModel):
    model_config = ConfigDict(extra="ignore"); cluster_id: str; started_at: str; ended_at: str; alert_count: int = Field(ge=1)  # noqa: E702
    cities: list[str] = Field(default_factory=list); categories: list[str] = Field(default_factory=list)  # noqa: E702


class OrefIntelRequest(BaseModel):
    model_config = ConfigDict(extra="ignore"); action: IntelAction = "barrage_clusters"; days: int = Field(default=7, ge=1); limit: int = Field(default=200, ge=1)  # noqa: E702
    cluster_window_seconds: int = Field(default=180, ge=10, le=3600); include_drills: bool = False; tenant_id: str = Field(default="default", max_length=128)  # noqa: E702


class OrefIntelResult(BaseModel):
    model_config = ConfigDict(extra="ignore"); ok: bool = True; action: str; status_code: int = 200; error_code: str | None = None; read_only: bool = True  # noqa: E702
    executed_write: bool = False; mode: str = "offline_fallback"; clusters: list[dict[str, Any]] = Field(default_factory=list)  # noqa: E702
    avg_alerts_per_barrage: float = 0.0; recovery_stats: dict[str, Any] | None = None; safe_windows: list[dict[str, Any]] = Field(default_factory=list)  # noqa: E702
    weekly_digest: dict[str, Any] | None = None; query_limit_applied: int = MAX_INTEL_LIMIT  # noqa: E702
    untrusted_data: str = ""; safety_disclaimer: str = OREF_V4_DISCLAIMER  # noqa: E702

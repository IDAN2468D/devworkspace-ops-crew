"""Pydantic v2 schemas, threat categories, error codes, and helpers for Phase 45 — oref-alerts-v2."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas_phase44_oref import (  # noqa: F401
    FORBIDDEN,
    OREF_INVALID_INPUT,
    OREF_SOURCE_DENIED,
    OREF_SUBSCRIBE_ACTION,
    OREF_UNSUBSCRIBE_ACTION,
    OREF_UPSTREAM_UNAVAILABLE,
    SAFETY_DISCLAIMER,
    OrefAlert,
    OrefAlertError,
    wrap_untrusted_oref,
)

ThreatCategory = Literal[
    "rockets", "uav_aircraft", "earthquake", "radiological", "hazardous_materials",
    "tsunami", "terrorist_infiltration", "all_clear", "pre_alert", "pre_alert_update", "unknown",
]
ThreatSeverity = Literal["info", "warning", "critical"]

OREF_WEBHOOK_DENIED = "OREF_WEBHOOK_DENIED"
OREF_WEBHOOK_FAILED = "OREF_WEBHOOK_FAILED"
OREF_SHELTER_SOURCE_DENIED = "OREF_SHELTER_SOURCE_DENIED"
OREF_SHELTER_UPSTREAM_UNAVAILABLE = "OREF_SHELTER_UPSTREAM_UNAVAILABLE"
OREF_DB_READONLY_VIOLATION = "OREF_DB_READONLY_VIOLATION"
OREF_DB_TIMEOUT = "OREF_DB_TIMEOUT"
OREF_HITL_REJECTED = "OREF_HITL_REJECTED"
OREF_PROFILE_NOT_FOUND = "OREF_PROFILE_NOT_FOUND"
OREF_DRILL_RATE_LIMITED = "OREF_DRILL_RATE_LIMITED"
OREF_KAFKA_UNAVAILABLE = "OREF_KAFKA_UNAVAILABLE"

OREF_V2_ERROR_STATUS: dict[str, int] = {
    OREF_INVALID_INPUT: 400, FORBIDDEN: 403, OREF_SOURCE_DENIED: 403,
    OREF_WEBHOOK_DENIED: 403, OREF_SHELTER_SOURCE_DENIED: 403, OREF_DB_READONLY_VIOLATION: 403,
    OREF_HITL_REJECTED: 403, OREF_PROFILE_NOT_FOUND: 404, OREF_DRILL_RATE_LIMITED: 429,
    OREF_WEBHOOK_FAILED: 502, OREF_UPSTREAM_UNAVAILABLE: 503,
    OREF_SHELTER_UPSTREAM_UNAVAILABLE: 503, OREF_KAFKA_UNAVAILABLE: 503, OREF_DB_TIMEOUT: 504,
}

# cat -> (threat_category, label_he, label_en, severity, map_color_hex, is_pre_alert, is_all_clear)
THREAT_CATEGORY_MAP: dict[str, tuple[ThreatCategory, str, str, ThreatSeverity, str, bool, bool]] = {
    "1": ("rockets", "ירי רקטות וטילים", "Rockets and Missiles", "critical", "#DC2626", False, False),
    "2": ("uav_aircraft", "חדירת כלי טיס עוין", "Hostile Aircraft / UAV", "critical", "#7C3AED", False, False),
    "3": ("earthquake", "רעידת אדמה", "Earthquake", "critical", "#EA580C", False, False),
    "4": ("radiological", "אירוע רדיולוגי", "Radiological Event", "critical", "#B91C1C", False, False),
    "5": ("hazardous_materials", "אירוע חומרים מסוכנים", "Hazardous Materials", "critical", "#CA8A04", False, False),
    "6": ("tsunami", "חשש לצונאמי", "Tsunami Warning", "critical", "#0284C7", False, False),
    "7": ("terrorist_infiltration", "חדירת מחבלים", "Terrorist Infiltration", "critical", "#991B1B", False, False),
    "10": ("all_clear", "סיום אירוע", "All Clear", "info", "#16A34A", False, True),
    "13": ("pre_alert", "התרעה מקדימה", "Pre-Alert", "warning", "#D97706", True, False),
    "14": ("pre_alert_update", "עדכון התרעה מקדימה", "Pre-Alert Update", "warning", "#D97706", True, False),
}
_UNKNOWN_THREAT: tuple[ThreatCategory, str, str, ThreatSeverity, str, bool, bool] = (
    "unknown", "התרעת פיקוד העורף", "Home Front Alert", "warning", "#6B7280", False, False,
)
DEFAULT_QUIET_OVERRIDE_CATEGORIES: tuple[ThreatCategory, ...] = (
    "rockets", "uav_aircraft", "earthquake", "terrorist_infiltration",
)


_ALL_CLEAR_TITLE_MARKERS: tuple[str, ...] = ("האירוע הסתיים", "ניתן לצאת", "all clear")


def classify_threat_category(cat: str | int | None, *, title: str | None = None) -> dict[str, Any]:
    """Map raw Pikud HaOref `cat` code (and live `title` override for all-clear) to ThreatCategory metadata."""
    key = str(cat if cat is not None else "").strip()
    t_low = (title or "").strip().lower()
    if t_low and any(m in t_low for m in _ALL_CLEAR_TITLE_MARKERS):
        tc, he, en, sev, color, is_pre, is_clr = THREAT_CATEGORY_MAP["10"]
    else:
        tc, he, en, sev, color, is_pre, is_clr = THREAT_CATEGORY_MAP.get(key, _UNKNOWN_THREAT)
    return {
        "cat": key or "unknown", "threat_category": tc, "threat_label_he": he,
        "threat_label_en": en, "severity": sev, "map_color_hex": color,
        "is_pre_alert": is_pre, "is_all_clear": is_clr,
    }


def mask_chat_id(chat_id: str | int | None) -> str:
    """Mask Telegram chat_id preserving at most the trailing 4 characters."""
    raw = str(chat_id or "").strip()
    return f"****{raw[-4:]}" if len(raw) > 4 else ("****" if raw else "")


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class OrefCountdownState(BaseModel):
    model_config = ConfigDict(extra="ignore")
    countdown_id: str; chat_id_masked: str = ""; message_id: int | None = None  # noqa: E702
    started_at: str = Field(default_factory=_utc_now_iso); shelter_exit_at: str  # noqa: E702
    countdown_total_seconds: int = 600; remaining_seconds: int = 600  # noqa: E702
    status: Literal["active", "completed", "cancelled"] = "active"; last_edited_at: str | None = None  # noqa: E702


class OrefAlertV2(OrefAlert):
    """Backward-compatible Phase 45 extension of Phase 44 OrefAlert."""
    threat_category: ThreatCategory = "unknown"
    threat_label_he: str = "התרעת פיקוד העורף"
    threat_label_en: str = "Home Front Alert"
    severity: ThreatSeverity = "warning"
    map_color_hex: str = "#6B7280"
    is_pre_alert: bool = False
    is_all_clear: bool = False
    is_drill: bool = False
    migun_seconds: int | None = None
    migun_by_city: dict[str, int] = Field(default_factory=dict)
    migun_label_he: str = "פעל לפי הנחיות פיקוד העורף"
    countdown: OrefCountdownState | None = None
    safety_disclaimer: str = SAFETY_DISCLAIMER


class OrefDebounceBatch(BaseModel):
    model_config = ConfigDict(extra="ignore")
    batch_id: str
    window_seconds: int = Field(default=7, ge=0, le=30)
    wave_count: int = Field(default=1, ge=1)
    alert_ids: list[str] = Field(default_factory=list)
    cat: str = "1"
    threat_category: ThreatCategory = "rockets"
    threat_label_he: str = "ירי רקטות וטילים"
    severity: ThreatSeverity = "critical"
    merged_cities: list[str] = Field(default_factory=list)
    migun_seconds: int | None = None
    first_seen_at: str
    flushed_at: str
    is_drill: bool = False
    source: str = "live"
    untrusted_data: str = ""


class QuietHoursConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    enabled: bool = False; start: str = Field(default="23:00", pattern=r"^\d{2}:\d{2}$")  # noqa: E702
    end: str = Field(default="07:00", pattern=r"^\d{2}:\d{2}$"); timezone: str = "Asia/Jerusalem"  # noqa: E702


class SubscriptionProfile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    profile_id: str
    tenant_id: str = "default"
    chat_id: str
    name: str = Field(..., min_length=1, max_length=64)
    cities: list[str] = Field(default_factory=lambda: ["*"])
    quiet_hours: QuietHoursConfig = Field(default_factory=QuietHoursConfig)
    quiet_override_categories: list[ThreatCategory] = Field(default_factory=lambda: list(DEFAULT_QUIET_OVERRIDE_CATEGORIES))
    priority: Literal["normal", "high", "critical"] = "critical"
    enabled: bool = True
    updated_at: str = Field(default_factory=_utc_now_iso)


class OrefKafkaEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore")
    event_id: str; topic: str; schema_version: str = "2.0"  # noqa: E702
    occurred_at: str = Field(default_factory=_utc_now_iso); correlation_id: str = ""  # noqa: E702
    safety_disclaimer: str = SAFETY_DISCLAIMER; payload: dict[str, Any] = Field(default_factory=dict)  # noqa: E702


class OrefStatsResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; window_days: int = 7; total_alerts: int = 0; previous_window_alerts: int = 0  # noqa: E702
    weekly_delta_pct: float = 0.0; peak_hours: list[dict[str, int]] = Field(default_factory=list)  # noqa: E702
    quietest_hours: list[dict[str, int]] = Field(default_factory=list)
    top_cities: list[dict[str, Any]] = Field(default_factory=list); by_category: dict[str, int] = Field(default_factory=dict)  # noqa: E702
    chart_png_base64: str | None = None; read_only: bool = True; query_limit_applied: int = 500  # noqa: E702
    safety_disclaimer: str = SAFETY_DISCLAIMER


class OrefShelterRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str; name: str; city: str; address: str = ""; lat: float; lng: float  # noqa: E702
    distance_m: int | None = None; accessible: bool = False  # noqa: E702
    source: str = "data.gov.il_offline_fallback"; untrusted_data: str = ""  # noqa: E702


class OrefSheltersResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; mode: Literal["live", "offline_fallback"] = "offline_fallback"; count: int = 0  # noqa: E702
    shelters: list[OrefShelterRecord] = Field(default_factory=list); safety_disclaimer: str = SAFETY_DISCLAIMER  # noqa: E702


class OrefDrillReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; is_drill: bool = True; city: str; waves_sent: int = 2; all_clear_sent: bool = True  # noqa: E702
    latency_ms: dict[str, float] = Field(default_factory=dict); safety_disclaimer: str = SAFETY_DISCLAIMER  # noqa: E702

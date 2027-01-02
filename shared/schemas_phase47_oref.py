"""Pydantic v2 schemas, error codes, scene hints, and helpers for Phase 47 (oref-alerts-v3)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas_phase45_oref import (  # noqa: F401
    FORBIDDEN,
    OREF_INVALID_INPUT,
    OREF_V2_ERROR_STATUS,
    SAFETY_DISCLAIMER,
    ThreatCategory,
    mask_chat_id,
    wrap_untrusted_oref,
)

OREF_CHECKIN_NOT_FOUND = "OREF_CHECKIN_NOT_FOUND"
OREF_REPLAY_RATE_LIMITED = "OREF_REPLAY_RATE_LIMITED"
OREF_MEETING_FORBIDDEN = "OREF_MEETING_FORBIDDEN"
OREF_GEOFENCE_NOT_FOUND = "OREF_GEOFENCE_NOT_FOUND"
OREF_NOTIFY_MEETING_PAUSE_ACTION = "oref_notify_meeting_pause"

OREF_V3_ERROR_STATUS: dict[str, int] = {
    **OREF_V2_ERROR_STATUS,
    OREF_CHECKIN_NOT_FOUND: 404,
    OREF_GEOFENCE_NOT_FOUND: 404,
    OREF_MEETING_FORBIDDEN: 403,
    OREF_REPLAY_RATE_LIMITED: 429,
}

IL_LAT_MIN, IL_LAT_MAX = 29.0, 33.6
IL_LNG_MIN, IL_LNG_MAX = 34.0, 36.0
AIRPORT_ZONES: tuple[str, ...] = ("לוד", "איירפורט סיטי", "נתב\"ג", "נמל התעופה בן גוריון")

CheckInStatus = Literal["safe", "in_shelter", "need_help", "pending"]
CorridorRisk = Literal["clear", "elevated", "active"]
ReplayScenario = Literal["rockets_wave", "uav_north", "earthquake", "pre_alert_to_all_clear"]

# threat_category -> (scene_hint, recommended_actions, previous_scene_restore)
THREAT_SCENE_MAP: dict[str, tuple[str, list[str], bool]] = {
    "rockets": ("critical_shelter_red", ["corridor_lights_on", "alert_blink", "mute_media"], False),
    "uav_aircraft": ("uav_purple", ["corridor_lights_on", "alert_blink", "close_blinds"], False),
    "earthquake": ("earthquake_orange", ["corridor_lights_on", "unlock_doors"], False),
    "radiological": ("hazmat_red", ["close_windows", "hvac_off", "corridor_lights_on"], False),
    "hazardous_materials": ("hazmat_amber", ["close_windows", "hvac_off"], False),
    "tsunami": ("tsunami_blue", ["evacuate_notice", "corridor_lights_on"], False),
    "terrorist_infiltration": ("infiltration_crimson", ["lock_doors", "lights_off_outside"], False),
    "pre_alert": ("pre_alert_amber", ["soft_amber_pulse"], False),
    "pre_alert_update": ("pre_alert_amber", ["soft_amber_pulse"], False),
    "all_clear": ("all_clear_green", ["restore_previous_scene"], True),
    "unknown": ("alert_neutral", ["corridor_lights_on"], False),
}


def resolve_scene_metadata(threat_category: str, *, is_all_clear: bool = False) -> dict[str, Any]:
    """Return backward-compatible Home Assistant scene hint metadata for a threat category."""
    key = "all_clear" if is_all_clear else (threat_category or "unknown").strip().lower()
    hint, actions, restore = THREAT_SCENE_MAP.get(key, THREAT_SCENE_MAP["unknown"])
    return {"scene_hint": hint, "recommended_actions": list(actions), "previous_scene_restore": restore}


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class CheckInCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    chat_id: str = Field(..., min_length=1, max_length=64)
    alert_id: str = Field(default="", max_length=80)
    cities: list[str] = Field(default_factory=list, max_length=25)
    expected_participants: int = Field(default=1, ge=1, le=100)
    reminder_after_seconds: int = Field(default=180, ge=30, le=1800)


class CheckInRespondRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str = Field(..., min_length=1, max_length=64)
    status: Literal["safe", "in_shelter", "need_help"]
    note: str = Field(default="", max_length=160)


class CheckInSessionView(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True
    session_id: str
    tenant_id: str = "default"
    chat_id_masked: str
    alert_id: str = ""
    cities: list[str] = Field(default_factory=list)
    expected_participants: int = 1
    reminder_after_seconds: int = 180
    counts: dict[str, int] = Field(default_factory=dict)
    responses: list[dict[str, str]] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    safety_disclaimer: str = SAFETY_DISCLAIMER


class GeofenceUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    chat_id: str = Field(..., min_length=1, max_length=64)
    city: str | None = Field(default=None, max_length=128)
    lat: float | None = Field(default=None)
    lng: float | None = Field(default=None)
    ttl_hours: int = Field(default=4, ge=1, le=24)


class GeofenceRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True
    chat_id_masked: str
    resolved_city: str
    ttl_hours: int = 4
    expires_at: str
    created_at: str = Field(default_factory=utc_now_iso)
    safety_disclaimer: str = SAFETY_DISCLAIMER


class CorridorReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True
    corridor_risk: CorridorRisk = "clear"
    window_minutes: int = 60
    include_airport: bool = True
    airport_status: CorridorRisk = "clear"
    matched_route_cities: list[str] = Field(default_factory=list)
    matched_airport_cities: list[str] = Field(default_factory=list)
    guidance_he: str = ""
    untrusted_data: str = ""
    safety_disclaimer: str = SAFETY_DISCLAIMER


class VoiceStatusResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True
    active: bool = False
    city: str | None = None
    threat_category: str = "all_clear"
    threat_label_he: str = "שגרה"
    migun_seconds: int | None = None
    remaining_seconds: int | None = None
    speech_text: str = ""
    untrusted_data: str = ""
    safety_disclaimer: str = SAFETY_DISCLAIMER


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    scenario: ReplayScenario = "rockets_wave"
    city: str = Field(default="תל אביב - מרכז העיר", min_length=1, max_length=128)


class ReplayReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True
    is_drill: bool = True
    source: Literal["replay"] = "replay"
    scenario: str
    city: str
    events_emitted: list[dict[str, Any]] = Field(default_factory=list)
    safety_disclaimer: str = SAFETY_DISCLAIMER


class MeetingPauseProposalRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    meeting_title: str = Field(default="פגישה פעילה", min_length=1, max_length=120)
    attendees_count: int = Field(default=1, ge=1, le=200)
    threat_category: str = Field(default="rockets", max_length=64)
    cities: list[str] = Field(default_factory=list, max_length=12)
    is_pre_alert: bool = False
    is_all_clear: bool = False
    migun_seconds: int | None = Field(default=None, ge=0, le=600)
    opt_in_auto_notify: bool = False


__all__ = [
    "AIRPORT_ZONES", "CheckInCreateRequest", "CheckInRespondRequest", "CheckInSessionView",
    "CheckInStatus", "CorridorReport", "CorridorRisk", "GeofenceRecord", "GeofenceUpsertRequest",
    "IL_LAT_MAX", "IL_LAT_MIN", "IL_LNG_MAX", "IL_LNG_MIN", "MeetingPauseProposalRequest",
    "OREF_CHECKIN_NOT_FOUND", "OREF_GEOFENCE_NOT_FOUND", "OREF_MEETING_FORBIDDEN",
    "OREF_NOTIFY_MEETING_PAUSE_ACTION", "OREF_REPLAY_RATE_LIMITED", "OREF_V3_ERROR_STATUS",
    "ReplayReport", "ReplayRequest", "ReplayScenario", "THREAT_SCENE_MAP", "VoiceStatusResponse",
    "resolve_scene_metadata", "utc_now_iso",
]

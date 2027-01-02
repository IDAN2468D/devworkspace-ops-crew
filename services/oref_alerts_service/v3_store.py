"""In-memory tenant-isolated store for Phase 47 check-ins, TTL geofencing, and replay rate limits."""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from shared.oref_zones_data import ALL_ZONE_COORDS
from shared.schemas_phase45_oref import OrefAlertError
from shared.schemas_phase47_oref import (
    IL_LAT_MAX,
    IL_LAT_MIN,
    IL_LNG_MAX,
    IL_LNG_MIN,
    OREF_CHECKIN_NOT_FOUND,
    OREF_GEOFENCE_NOT_FOUND,
    OREF_INVALID_INPUT,
    OREF_REPLAY_RATE_LIMITED,
    SAFETY_DISCLAIMER,
    CheckInCreateRequest,
    CheckInRespondRequest,
    CheckInSessionView,
    GeofenceRecord,
    GeofenceUpsertRequest,
    mask_chat_id,
)

MAX_CHECKIN_SESSIONS = 300
MAX_GEOFENCES = 500
REPLAY_MAX_PER_WINDOW = 3
REPLAY_WINDOW_SECONDS = 60.0


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def resolve_nearest_zone(lat: float, lng: float) -> str:
    """Validate Israel bounds and map one-time coordinates to nearest alert zone name (no GPS stored)."""
    if not (math.isfinite(lat) and math.isfinite(lng)):
        raise OrefAlertError("Coordinates must be finite numbers.", code=OREF_INVALID_INPUT, status_code=400)
    if not (IL_LAT_MIN <= lat <= IL_LAT_MAX and IL_LNG_MIN <= lng <= IL_LNG_MAX):
        raise OrefAlertError("Coordinates out of valid Israel bounds.", code=OREF_INVALID_INPUT, status_code=400)
    best_name, best_dist = "תל אביב", float("inf")
    for name, (z_lat, z_lng, _ascii) in ALL_ZONE_COORDS.items():
        d = _haversine_km(lat, lng, z_lat, z_lng)
        if d < best_dist:
            best_name, best_dist = name, d
    return best_name


class OrefV3StateStore:
    """Thread-safe store for tenant-isolated check-in sessions, TTL geofences, and replay throttling."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._checkins: dict[tuple[str, str], dict[str, Any]] = {}
        self._geofences: dict[tuple[str, str], tuple[float, GeofenceRecord]] = {}
        self._replay_hits: dict[str, deque[float]] = defaultdict(deque)

    def _to_checkin_view(self, raw: dict[str, Any]) -> CheckInSessionView:
        resp_map: dict[str, dict[str, str]] = raw["responses"]
        counts = {"safe": 0, "in_shelter": 0, "need_help": 0}
        for entry in resp_map.values():
            st = entry["status"]
            if st in counts:
                counts[st] += 1
        counts["pending"] = max(0, int(raw["expected_participants"]) - len(resp_map))
        return CheckInSessionView(
            session_id=raw["session_id"],
            tenant_id=raw["tenant_id"],
            chat_id_masked=raw["chat_id_masked"],
            alert_id=raw["alert_id"],
            cities=list(raw["cities"]),
            expected_participants=raw["expected_participants"],
            reminder_after_seconds=raw["reminder_after_seconds"],
            counts=counts,
            responses=list(resp_map.values()),
            created_at=raw["created_at"],
            safety_disclaimer=SAFETY_DISCLAIMER,
        )

    def create_checkin(self, tenant_id: str, req: CheckInCreateRequest) -> CheckInSessionView:
        sid = f"chk_{uuid4().hex[:8]}"
        now_iso = datetime.now(UTC).isoformat()
        raw = {
            "session_id": sid,
            "tenant_id": tenant_id,
            "chat_id_masked": mask_chat_id(req.chat_id),
            "alert_id": req.alert_id,
            "cities": list(req.cities)[:25],
            "expected_participants": req.expected_participants,
            "reminder_after_seconds": req.reminder_after_seconds,
            "responses": {},
            "created_at": now_iso,
        }
        with self._lock:
            self._checkins[(tenant_id, sid)] = raw
            while len(self._checkins) > MAX_CHECKIN_SESSIONS:
                self._checkins.pop(next(iter(self._checkins)))
        return self._to_checkin_view(raw)

    def respond_checkin(self, tenant_id: str, session_id: str, req: CheckInRespondRequest) -> CheckInSessionView:
        with self._lock:
            raw = self._checkins.get((tenant_id, session_id))
            if raw is None:
                raise OrefAlertError(f"Check-in session '{session_id}' not found.", code=OREF_CHECKIN_NOT_FOUND, status_code=404)
            u_masked = mask_chat_id(req.user_id)
            raw["responses"][u_masked] = {
                "user_id_masked": u_masked,
                "status": req.status,
                "note": req.note[:160],
                "responded_at": datetime.now(UTC).isoformat(),
            }
            return self._to_checkin_view(raw)

    def get_checkin(self, tenant_id: str, session_id: str) -> CheckInSessionView:
        with self._lock:
            raw = self._checkins.get((tenant_id, session_id))
            if raw is None:
                raise OrefAlertError(f"Check-in session '{session_id}' not found.", code=OREF_CHECKIN_NOT_FOUND, status_code=404)
            return self._to_checkin_view(raw)

    def upsert_geofence(self, tenant_id: str, req: GeofenceUpsertRequest, *, now_ts: float | None = None) -> GeofenceRecord:
        if (req.lat is None) != (req.lng is None):
            raise OrefAlertError("Both lat and lng must be provided together.", code=OREF_INVALID_INPUT, status_code=400)
        if req.lat is not None and req.lng is not None:
            resolved_city = resolve_nearest_zone(req.lat, req.lng)
        elif req.city and req.city.strip():
            resolved_city = req.city.strip()
        else:
            raise OrefAlertError("Either city or lat/lng must be provided.", code=OREF_INVALID_INPUT, status_code=400)
        cur = time.time() if now_ts is None else now_ts
        exp_ts = cur + (req.ttl_hours * 3600.0)
        rec = GeofenceRecord(
            chat_id_masked=mask_chat_id(req.chat_id),
            resolved_city=resolved_city,
            ttl_hours=req.ttl_hours,
            expires_at=(datetime.fromtimestamp(cur, tz=UTC) + timedelta(hours=req.ttl_hours)).isoformat(),
            created_at=datetime.fromtimestamp(cur, tz=UTC).isoformat(),
            safety_disclaimer=SAFETY_DISCLAIMER,
        )
        key = (tenant_id, req.chat_id.strip())
        with self._lock:
            self._geofences[key] = (exp_ts, rec)
            while len(self._geofences) > MAX_GEOFENCES:
                self._geofences.pop(next(iter(self._geofences)))
        return rec

    def get_geofence(self, tenant_id: str, chat_id: str, *, now_ts: float | None = None) -> GeofenceRecord:
        cur = time.time() if now_ts is None else now_ts
        key = (tenant_id, chat_id.strip())
        with self._lock:
            entry = self._geofences.get(key)
            if entry is None or entry[0] <= cur:
                self._geofences.pop(key, None)
                raise OrefAlertError("Active geofence not found.", code=OREF_GEOFENCE_NOT_FOUND, status_code=404)
            return entry[1]

    def delete_geofence(self, tenant_id: str, chat_id: str) -> bool:
        with self._lock:
            return self._geofences.pop((tenant_id, chat_id.strip()), None) is not None

    def check_replay_rate_limit(self, tenant_id: str, *, now_mono: float | None = None) -> None:
        now_m = time.monotonic() if now_mono is None else now_mono
        with self._lock:
            bucket = self._replay_hits[tenant_id]
            while bucket and now_m - bucket[0] > REPLAY_WINDOW_SECONDS:
                bucket.popleft()
            if len(bucket) >= REPLAY_MAX_PER_WINDOW:
                raise OrefAlertError(
                    f"Max {REPLAY_MAX_PER_WINDOW} replays per {int(REPLAY_WINDOW_SECONDS)}s per tenant.",
                    code=OREF_REPLAY_RATE_LIMITED,
                    status_code=429,
                )
            bucket.append(now_m)


__all__ = ["OrefV3StateStore", "REPLAY_MAX_PER_WINDOW", "REPLAY_WINDOW_SECONDS", "resolve_nearest_zone"]

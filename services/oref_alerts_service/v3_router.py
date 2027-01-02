"""FastAPI APIRouter for Phase 47 oref-alerts-v3 endpoints (mounted on :8017)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Header, Query
from fastapi.responses import JSONResponse

from services.notification_service.services.oref_meeting_guard import build_meeting_pause_proposal
from services.oref_alerts_service.client import build_alert_from_payload
from services.oref_alerts_service.debounce import MultiWaveDebouncer
from services.oref_alerts_service.v3_corridor import (
    build_replay_events,
    build_voice_status,
    evaluate_corridor_alerts,
)
from services.oref_alerts_service.v3_store import OrefV3StateStore
from shared.oref_playbooks_data import get_playbook, list_playbooks
from shared.schemas_phase45_oref import FORBIDDEN, SAFETY_DISCLAIMER, OrefAlertError
from shared.schemas_phase47_oref import (
    OREF_MEETING_FORBIDDEN,
    CheckInCreateRequest,
    CheckInRespondRequest,
    GeofenceUpsertRequest,
    MeetingPauseProposalRequest,
    ReplayReport,
    ReplayRequest,
)

_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})


def _err(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"ok": False, "error_code": code, "message": message, "safety_disclaimer": SAFETY_DISCLAIMER},
    )


def _tenant(hdr: str | None) -> str:
    return (hdr or "default").strip() or "default"


def create_v3_router(poller: Any, store: OrefV3StateStore | None = None) -> APIRouter:
    """Create Phase 47 APIRouter backed by OrefAlertPoller and OrefV3StateStore."""
    v3_store = store or OrefV3StateStore()
    router = APIRouter(prefix="/api/v1/oref", tags=["oref-alerts-v3"])

    @router.get("/playbooks")
    def api_playbooks(category: str | None = Query(default=None, max_length=64)) -> dict[str, Any]:
        return get_playbook(category) if category else list_playbooks()

    @router.post("/checkins", status_code=201)
    def api_create_checkin(
        body: CheckInCreateRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_role: str | None = Header(default="admin"),
    ) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, FORBIDDEN, "Creating check-in requires operator, developer, or admin role.")
        return v3_store.create_checkin(_tenant(x_tenant_id), body).model_dump(mode="json")

    @router.get("/checkins/{session_id}")
    def api_get_checkin(session_id: str, x_tenant_id: str | None = Header(default=None)) -> Any:
        try:
            return v3_store.get_checkin(_tenant(x_tenant_id), session_id).model_dump(mode="json")
        except OrefAlertError as exc:
            return _err(exc.status_code, exc.code, str(exc))

    @router.post("/checkins/{session_id}/respond")
    def api_respond_checkin(
        session_id: str,
        body: CheckInRespondRequest,
        x_tenant_id: str | None = Header(default=None),
    ) -> Any:
        try:
            return v3_store.respond_checkin(_tenant(x_tenant_id), session_id, body).model_dump(mode="json")
        except OrefAlertError as exc:
            return _err(exc.status_code, exc.code, str(exc))

    @router.post("/geofence", status_code=201)
    def api_upsert_geofence(
        body: GeofenceUpsertRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_role: str | None = Header(default="admin"),
    ) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, FORBIDDEN, "Setting geofence requires operator, developer, or admin role.")
        try:
            return v3_store.upsert_geofence(_tenant(x_tenant_id), body).model_dump(mode="json")
        except OrefAlertError as exc:
            return _err(exc.status_code, exc.code, str(exc))

    @router.get("/geofence/{chat_id}")
    def api_get_geofence(chat_id: str, x_tenant_id: str | None = Header(default=None)) -> Any:
        try:
            return v3_store.get_geofence(_tenant(x_tenant_id), chat_id).model_dump(mode="json")
        except OrefAlertError as exc:
            return _err(exc.status_code, exc.code, str(exc))

    @router.delete("/geofence/{chat_id}")
    def api_delete_geofence(
        chat_id: str,
        x_tenant_id: str | None = Header(default=None),
        x_user_role: str | None = Header(default="admin"),
    ) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, FORBIDDEN, "Deleting geofence requires operator, developer, or admin role.")
        removed = v3_store.delete_geofence(_tenant(x_tenant_id), chat_id)
        return {"ok": True, "deleted": removed, "safety_disclaimer": SAFETY_DISCLAIMER}

    @router.get("/corridor")
    def api_corridor(
        cities: str = Query(default="", max_length=300),
        window_minutes: int = Query(default=60, ge=5, le=360),
        include_airport: bool = Query(default=True),
    ) -> dict[str, Any]:
        route_list = [c.strip() for c in cities.split(",") if c.strip()]
        hist = [a.model_dump(mode="json") for a in poller.get_history(limit=100)]
        return evaluate_corridor_alerts(
            hist, route_cities=route_list, window_minutes=window_minutes, include_airport=include_airport,
        ).model_dump(mode="json")

    @router.get("/voice-status")
    def api_voice_status(city: str | None = Query(default=None, max_length=128)) -> dict[str, Any]:
        return build_voice_status(poller.get_active(city=city), city=city).model_dump(mode="json")

    @router.post("/meeting-pause-proposal")
    def api_meeting_pause_proposal(
        body: MeetingPauseProposalRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_role: str | None = Header(default="admin"),
    ) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, OREF_MEETING_FORBIDDEN, "Meeting pause proposal requires operator, developer, or admin role.")
        return build_meeting_pause_proposal(body, tenant_id=_tenant(x_tenant_id))

    @router.post("/replay")
    async def api_replay(
        body: ReplayRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_role: str | None = Header(default="admin"),
    ) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, FORBIDDEN, "Replay requires operator, developer, or admin role.")
        tid = _tenant(x_tenant_id)
        try:
            v3_store.check_replay_rate_limit(tid)
        except OrefAlertError as exc:
            return _err(exc.status_code, exc.code, str(exc))
        specs = build_replay_events(body.scenario, body.city)
        debouncer = MultiWaveDebouncer(window_seconds=poller.debouncer.window_seconds)
        emitted: list[dict[str, Any]] = []
        for idx, spec in enumerate(specs):
            alert = build_alert_from_payload(
                {"id": f"replay-{uuid4().hex[:6]}-{idx}", "cat": spec["cat"], "title": spec["title"], "desc": "סימולציית Replay בלבד", "data": spec["cities"]},
                source="replay",
                is_drill=True,
            )
            poller.storage.record_alert(alert)
            if alert.is_all_clear:
                await poller.kafka_publisher.publish_cleared(alert)
            else:
                debouncer.add(alert)
            emitted.append({"id": alert.id, "cat": alert.cat, "threat_category": alert.threat_category, "is_drill": True, "source": "replay", "cities": alert.cities})
        for batch in debouncer.flush_all():
            await poller.kafka_publisher.publish_triggered(batch)
        return ReplayReport(scenario=body.scenario, city=body.city, events_emitted=emitted).model_dump(mode="json")

    return router


__all__ = ["create_v3_router"]

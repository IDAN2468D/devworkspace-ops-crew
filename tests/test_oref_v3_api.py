"""Unit & API tests for Phase 47 (oref-alerts-v3) endpoints on oref-alerts-service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from services.oref_alerts_service.client import OrefClient, build_alert_from_payload
from services.oref_alerts_service.main import create_app
from services.oref_alerts_service.poller import OrefAlertPoller
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER


def _build_client(tmp_path: Path) -> tuple[TestClient, OrefAlertPoller]:
    client = OrefClient(live_enabled=False, offline_fallback=True)
    poller = OrefAlertPoller(client, state_db_path=str(tmp_path / "oref_v3.db"), kafka_enabled=False)
    app = create_app(poller=poller)
    return TestClient(app), poller


def test_playbooks_all_and_single(tmp_path: Path) -> None:
    tc, _ = _build_client(tmp_path)
    r_all = tc.get("/api/v1/oref/playbooks")
    assert r_all.status_code == 200
    data = r_all.json()
    assert data["ok"] is True and data["count"] >= 10
    assert data["official_url"] == "https://www.oref.org.il"
    assert data["safety_disclaimer"] == SAFETY_DISCLAIMER

    r_eq = tc.get("/api/v1/oref/playbooks?category=earthquake")
    assert r_eq.status_code == 200
    eq = r_eq.json()
    assert eq["category"] == "earthquake" and len(eq["steps_he"]) >= 2


def test_checkins_crud_tenant_isolation_and_pii_masking(tmp_path: Path) -> None:
    tc, _ = _build_client(tmp_path)
    denied = tc.post("/api/v1/oref/checkins", json={"chat_id": "99887766"}, headers={"X-User-Role": "viewer"})
    assert denied.status_code == 403

    created = tc.post(
        "/api/v1/oref/checkins",
        json={"chat_id": "99887766", "alert_id": "a1", "cities": ["תל אביב"], "expected_participants": 2},
        headers={"X-Tenant-ID": "t-a", "X-User-Role": "operator"},
    )
    assert created.status_code == 201
    sid = created.json()["session_id"]
    assert created.json()["chat_id_masked"] == "****7766"
    assert "99887766" not in created.text

    other_tenant = tc.get(f"/api/v1/oref/checkins/{sid}", headers={"X-Tenant-ID": "t-b"})
    assert other_tenant.status_code == 404
    assert other_tenant.json()["error_code"] == "OREF_CHECKIN_NOT_FOUND"

    resp = tc.post(
        f"/api/v1/oref/checkins/{sid}/respond",
        json={"user_id": "11223344", "status": "safe", "note": "בסדר"},
        headers={"X-Tenant-ID": "t-a"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"] == {"safe": 1, "in_shelter": 0, "need_help": 0, "pending": 1}
    assert body["responses"][0]["user_id_masked"] == "****3344"
    assert "11223344" not in resp.text


def test_geofence_coords_ttl_and_bounds(tmp_path: Path) -> None:
    tc, _ = _build_client(tmp_path)
    bad = tc.post(
        "/api/v1/oref/geofence",
        json={"chat_id": "55551234", "lat": 48.8, "lng": 2.3, "ttl_hours": 4},
        headers={"X-User-Role": "operator"},
    )
    assert bad.status_code == 400 and bad.json()["error_code"] == "OREF_INVALID_INPUT"

    ok = tc.post(
        "/api/v1/oref/geofence",
        json={"chat_id": "55551234", "lat": 32.0808, "lng": 34.7810, "ttl_hours": 6},
        headers={"X-Tenant-ID": "t1", "X-User-Role": "operator"},
    )
    assert ok.status_code == 201
    rec = ok.json()
    assert rec["chat_id_masked"] == "****1234"
    assert rec["resolved_city"] and "lat" not in rec and "lng" not in rec

    got = tc.get("/api/v1/oref/geofence/55551234", headers={"X-Tenant-ID": "t1"})
    assert got.status_code == 200 and got.json()["resolved_city"] == rec["resolved_city"]

    deleted = tc.delete("/api/v1/oref/geofence/55551234", headers={"X-Tenant-ID": "t1", "X-User-Role": "operator"})
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True


def test_corridor_airport_and_voice_status(tmp_path: Path) -> None:
    tc, poller = _build_client(tmp_path)
    recent_iso = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    a_airport = build_alert_from_payload(
        {"id": "cor-1", "cat": "1", "title": "ירי רקטות וטילים", "desc": "היכנסו", "data": ["לוד", "תל אביב - מרכז העיר"], "alertDate": recent_iso},
        source="live",
    )
    poller._history.appendleft(a_airport)  # noqa: SLF001
    poller._active = [a_airport]  # noqa: SLF001

    cor = tc.get("/api/v1/oref/corridor?cities=תל%20אביב,ירושלים&include_airport=true")
    assert cor.status_code == 200
    c_data = cor.json()
    assert c_data["corridor_risk"] == "active"
    assert c_data["airport_status"] == "active"
    assert "לוד" in c_data["matched_airport_cities"]
    assert "<untrusted_data" in c_data["untrusted_data"]

    voice = tc.get("/api/v1/oref/voice-status?city=תל%20אביב")
    assert voice.status_code == 200
    v_data = voice.json()
    assert v_data["active"] is True and "התרעת" in v_data["speech_text"]
    assert v_data["safety_disclaimer"] == SAFETY_DISCLAIMER


def test_replay_rate_limit_and_stats_exclusion(tmp_path: Path) -> None:
    tc, _ = _build_client(tmp_path)
    stats_before = tc.get("/api/v1/oref/stats?days=7").json()
    assert "quietest_hours" in stats_before and len(stats_before["quietest_hours"]) == 5

    viewer = tc.post("/api/v1/oref/replay", json={"scenario": "rockets_wave", "city": "אשדוד"}, headers={"X-User-Role": "viewer"})
    assert viewer.status_code == 403

    for _ in range(3):
        r = tc.post("/api/v1/oref/replay", json={"scenario": "rockets_wave", "city": "אשדוד"}, headers={"X-Tenant-ID": "tr", "X-User-Role": "operator"})
        assert r.status_code == 200
        body = r.json()
        assert body["is_drill"] is True and body["source"] == "replay"
        assert len(body["events_emitted"]) == 3

    limited = tc.post("/api/v1/oref/replay", json={"scenario": "earthquake", "city": "חיפה"}, headers={"X-Tenant-ID": "tr", "X-User-Role": "operator"})
    assert limited.status_code == 429 and limited.json()["error_code"] == "OREF_REPLAY_RATE_LIMITED"

    stats_after = tc.get("/api/v1/oref/stats?days=7").json()
    assert stats_after["total_alerts"] == stats_before["total_alerts"]
    stats_with_drills = tc.get("/api/v1/oref/stats?days=7&include_drills=true").json()
    assert stats_with_drills["total_alerts"] >= stats_before["total_alerts"] + 1


def test_meeting_pause_proposal_endpoint(tmp_path: Path) -> None:
    tc, _ = _build_client(tmp_path)
    forbidden = tc.post("/api/v1/oref/meeting-pause-proposal", json={"meeting_title": "Daily"}, headers={"X-User-Role": "viewer"})
    assert forbidden.status_code == 403 and forbidden.json()["error_code"] == "OREF_MEETING_FORBIDDEN"

    pre = tc.post(
        "/api/v1/oref/meeting-pause-proposal",
        json={"meeting_title": "Daily", "threat_category": "pre_alert", "is_pre_alert": True},
        headers={"X-User-Role": "operator"},
    )
    assert pre.status_code == 200 and pre.json()["skipped"] is True and pre.json()["executed_write"] is False

    crit = tc.post(
        "/api/v1/oref/meeting-pause-proposal",
        json={"meeting_title": "Sync", "threat_category": "rockets", "cities": ["תל אביב"], "attendees_count": 4},
        headers={"X-User-Role": "operator"},
    )
    assert crit.status_code == 200
    body = crit.json()
    assert body["hitl_action_type"] == "oref_notify_meeting_pause"
    assert body["risk_level"] == "MEDIUM" and body["allow_auto_approve"] is False and body["executed_write"] is False

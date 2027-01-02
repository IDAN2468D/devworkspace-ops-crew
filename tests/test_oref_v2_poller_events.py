"""Offline deterministic tests for Phase 45 Oref v2 poller, debounce, storage, Kafka, profiles & drill."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from services.oref_alerts_service import config as oref_config
from services.oref_alerts_service.client import OrefClient, build_alert_from_payload
from services.oref_alerts_service.debounce import MultiWaveDebouncer
from services.oref_alerts_service.degraded_monitor import DegradedMonitor
from services.oref_alerts_service.kafka_publisher import OrefKafkaPublisher
from services.oref_alerts_service.main import create_app
from services.oref_alerts_service.poller import OrefAlertPoller
from services.oref_alerts_service.storage import OrefStorage
from services.oref_alerts_service.storage_ro import execute_readonly_query, validate_readonly_select
from shared import events_topics_phase45_oref as et45
from shared import oref_migun_data as migun
from shared import schemas_phase45_oref as s45
from shared.oref_zones_data import resolve_zone_coords


def _alert(aid: str, cat: str = "1", cities: list[str] | None = None, *, is_drill: bool = False) -> Any:
    return build_alert_from_payload(
        {"id": aid, "cat": cat, "title": "t", "desc": "d", "data": cities or ["אשדוד"], "alertDate": "2027-01-02T10:00:00Z"},
        source="drill" if is_drill else "live", is_drill=is_drill,
    )


@pytest.mark.parametrize(
    ("raw_cat", "expected", "severity", "is_pre", "is_clr"),
    [
        ("1", "rockets", "critical", False, False), ("2", "uav_aircraft", "critical", False, False),
        ("3", "earthquake", "critical", False, False), ("7", "terrorist_infiltration", "critical", False, False),
        ("13", "pre_alert", "warning", True, False), ("10", "all_clear", "info", False, True),
        ("99", "unknown", "warning", False, False), ("", "unknown", "warning", False, False),
    ],
)
def test_threat_cat_classification(raw_cat: str, expected: str, severity: str, is_pre: bool, is_clr: bool) -> None:
    info = s45.classify_threat_category(raw_cat)
    assert info["threat_category"] == expected and info["severity"] == severity
    assert info["is_pre_alert"] is is_pre and info["is_all_clear"] is is_clr
    if raw_cat:
        alert = _alert(f"c-{raw_cat}", raw_cat)
        assert alert.threat_category == expected and alert.safety_disclaimer == s45.SAFETY_DISCLAIMER


def test_build_alert_empty_cat_maps_to_unknown() -> None:
    empty_a = _alert("c-empty", "")
    assert empty_a.threat_category == "unknown" and empty_a.severity == "warning"
    none_a = build_alert_from_payload({"id": "c-none", "cat": None, "data": ["אשדוד"]})
    assert none_a.threat_category == "unknown" and none_a.severity == "warning"


def test_strictest_migun_and_dan_disambiguation() -> None:
    assert migun.resolve_migun_seconds("קיבוץ דן") == 15 and migun.resolve_migun_seconds("דן") == 90
    assert resolve_zone_coords("קיבוץ דן") != resolve_zone_coords("דן")
    strictest, by_city = migun.resolve_strictest_migun(["שדרות", "תל אביב - מרכז העיר"])
    assert strictest == 15 and by_city == {"שדרות": 15, "תל אביב - מרכז העיר": 90}
    multi = _alert("m-1", "1", ["תל אביב - מרכז העיר", "שדרות"])
    assert multi.migun_seconds == 15 and multi.migun_label_he == "15 שניות"
    unknown = _alert("m-2", "1", ["יישוב-שאינו-קיים-999"])
    assert unknown.migun_seconds is None and unknown.migun_label_he == migun.UNKNOWN_MIGUN_LABEL_HE


def test_multi_wave_debouncer_merges_and_flushes_all_clear() -> None:
    deb = MultiWaveDebouncer(window_seconds=7.0)
    assert deb.add(_alert("1001", "1", ["אשדוד"]), now=0.0) == []
    assert deb.add(_alert("1002", "1", ["אשקלון"]), now=2.0) == []
    assert deb.add(_alert("1003", "1", ["אשדוד", "יבנה"]), now=4.0) == []
    assert deb.add(_alert("eq-1", "3", ["ירושלים"]), now=4.5) == []
    clr = deb.add(_alert("clr-1", "10", ["אשדוד"]), now=5.0)
    assert len(clr) == 1 and clr[0].threat_category == "all_clear" and clr[0].window_seconds == 0
    assert deb.pending_count() == 4
    flushed = deb.flush_due(now=7.1)
    assert len(flushed) == 1 and flushed[0].threat_category == "rockets" and flushed[0].wave_count == 3
    assert flushed[0].merged_cities == ["אשדוד", "אשקלון", "יבנה"] and flushed[0].migun_seconds == 30
    flushed_eq = deb.flush_due(now=12.0)
    assert len(flushed_eq) == 1 and flushed_eq[0].threat_category == "earthquake"


def test_storage_and_readonly_db_guard(tmp_path: Path) -> None:
    store = OrefStorage(state_db_path=str(tmp_path / "oref_v2.db"))
    store.record_alert(_alert("h-1", "1", ["אשדוד"]))
    store.record_alert(_alert("h-2", "2", ["חיפה"]))
    store.record_alert(_alert("d-1", "1", ["אשדוד"], is_drill=True))
    stats = store.query_stats(window_days=7, include_drills=False)
    assert stats.total_alerts == 2 and stats.read_only is True and stats.query_limit_applied == 500
    assert stats.safety_disclaimer == s45.SAFETY_DISCLAIMER and store.query_stats(window_days=7, include_drills=True).total_alerts == 3
    for bad_sql in ("DELETE FROM oref_alert_history", "DROP TABLE subscriptions", "SELECT * FROM oref_alert_history; DROP TABLE subscriptions"):
        with pytest.raises(s45.OrefAlertError) as exc:
            validate_readonly_select(bad_sql)
        assert exc.value.code == s45.OREF_DB_READONLY_VIOLATION and exc.value.status_code == 403
    sql_capped, applied = validate_readonly_select("SELECT id FROM oref_alert_history LIMIT 9999")
    assert applied == 500 and "LIMIT 500" in sql_capped
    sql_no_lim, applied2 = validate_readonly_select("SELECT id FROM oref_alert_history")
    assert applied2 == 500 and sql_no_lim.endswith("LIMIT 500")
    store.engine.dispose()
    mem = OrefStorage(state_db_path=":memory:")
    with mem.engine.connect() as conn:
        conn.connection.driver_connection.create_function("slow_sleep", 0, lambda: time.sleep(0.25))  # type: ignore[union-attr]
    with pytest.raises(s45.OrefAlertError) as t_exc:
        execute_readonly_query(mem.engine, "SELECT slow_sleep() FROM (SELECT 1)", timeout_seconds=0.05)
    assert t_exc.value.code == s45.OREF_DB_TIMEOUT and t_exc.value.status_code == 504


def test_kafka_publisher_live_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    published, fallback_hits = [], []

    class _FakeBus:
        _producer = object()
        async def start_producer(self) -> None: pass
        async def stop(self) -> None: pass
        async def publish(self, topic: str, _et: str, payload: dict[str, Any], key: str = "") -> None: published.append((topic, payload))

    class _FailBus(_FakeBus):
        async def publish(self, topic: str, _et: str, payload: dict[str, Any], key: str = "") -> None: raise ConnectionError("broker down")

    class _FakeClient:
        def __init__(self, *a: Any, **kw: Any) -> None: pass
        async def __aenter__(self) -> _FakeClient: return self
        async def __aexit__(self, *a: Any) -> None: pass
        async def post(self, url: str, json: dict[str, Any] | None = None) -> httpx.Response:
            fallback_hits.append(url)
            return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    monkeypatch.setattr("services.oref_alerts_service.kafka_publisher.httpx.AsyncClient", _FakeClient)
    batch = MultiWaveDebouncer(window_seconds=0.0).add(_alert("k-1", "1", ["אשדוד"]))[0]

    async def _run() -> None:
        pub_ok = OrefKafkaPublisher(kafka_enabled=True, event_bus=_FakeBus())  # type: ignore[arg-type]
        await pub_ok.publish_triggered(batch)
        await pub_ok.publish_cleared(_alert("k-c", "10", ["אשדוד"]), previous_batch_id=batch.batch_id)
        await pub_ok.publish_degraded({"poller_state": "degraded", "error_code": "X", "degraded_duration_seconds": 65, "cooldown_seconds": 900, "recovered": False})
        assert [t for t, _ in published] == [et45.TOPIC_OREF_ALERT_TRIGGERED, et45.TOPIC_OREF_ALERT_CLEARED, et45.TOPIC_OREF_POLLER_DEGRADED]
        assert pub_ok.delivery_mode == "kafka"
        pub_fb = OrefKafkaPublisher(kafka_enabled=True, direct_notify_fallback=True, event_bus=_FailBus())  # type: ignore[arg-type]
        await pub_fb.publish_triggered(batch)
        assert pub_fb.delivery_mode == "fallback" and len(fallback_hits) == 1

    asyncio.run(_run())


def test_degraded_monitor_threshold_cooldown_and_recovery() -> None:
    mon = DegradedMonitor(threshold_seconds=60.0, cooldown_seconds=900.0)
    assert mon.record_state("degraded", error_code="OREF_UPSTREAM_UNAVAILABLE", now=10.0) is None
    assert mon.record_state("degraded", now=69.0) is None
    first = mon.record_state("degraded", now=75.0)
    assert first is not None and first["recovered"] is False and first["cooldown_seconds"] == 900 and first["degraded_duration_seconds"] == 65.0
    assert mon.record_state("degraded", now=130.0) is None
    rec = mon.record_state("running", now=140.0)
    assert rec is not None and rec["recovered"] is True and rec["degraded_duration_seconds"] == 130.0
    assert mon.record_state("running", now=150.0) is None


def test_profiles_crud_tenant_isolation_and_drill_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OREF_AUTO_POLL", "false")
    oref_config.get_oref_settings.cache_clear()
    try:
        poller = OrefAlertPoller(OrefClient(live_enabled=False, offline_fallback=True), state_db_path=":memory:")
        with TestClient(create_app(poller=poller)) as client:
            body = {"profile_id": "prof_home_01", "chat_id": "99887766", "name": "בית", "cities": ["אשדוד"]}
            assert client.post("/api/v1/oref/profiles", json=body, headers={"X-User-Role": "viewer"}).status_code == 403
            r_create = client.post("/api/v1/oref/profiles", json=body, headers={"X-Tenant-ID": "t-a", "X-User-Role": "admin"})
            assert r_create.status_code == 201 and r_create.json()["profile_id"] == "prof_home_01"
            assert client.get("/api/v1/oref/profiles/prof_home_01", headers={"X-Tenant-ID": "t-a"}).status_code == 200
            r_iso = client.get("/api/v1/oref/profiles/prof_home_01", headers={"X-Tenant-ID": "t-b"})
            assert r_iso.status_code == 404 and r_iso.json()["error_code"] == s45.OREF_PROFILE_NOT_FOUND
            assert client.put("/api/v1/oref/profiles/missing", json=body, headers={"X-Tenant-ID": "t-a"}).status_code == 404
            assert client.delete("/api/v1/oref/profiles/prof_home_01", headers={"X-Tenant-ID": "t-b"}).status_code == 404
            assert client.delete("/api/v1/oref/profiles/prof_home_01", headers={"X-Tenant-ID": "t-a"}).status_code == 200
            assert client.post("/api/v1/oref/drill", json={"city": "ראשון לציון", "chat_id": "u1"}, headers={"X-User-Role": "viewer"}).status_code == 403
            for _ in range(3):
                d = client.post("/api/v1/oref/drill", json={"city": "ראשון לציון", "chat_id": "u1"}, headers={"X-User-Role": "operator"}).json()
                assert d["is_drill"] is True and d["all_clear_sent"] is True and "total_e2e_ms" in d["latency_ms"]
            r_429 = client.post("/api/v1/oref/drill", json={"city": "ראשון לציון", "chat_id": "u1"}, headers={"X-User-Role": "operator"})
            assert r_429.status_code == 429 and r_429.json()["error_code"] == s45.OREF_DRILL_RATE_LIMITED
            assert json.loads(r_429.text)["safety_disclaimer"] == s45.SAFETY_DISCLAIMER
    finally:
        oref_config.get_oref_settings.cache_clear()


def test_all_clear_title_override_and_live_history_merge() -> None:
    a = build_alert_from_payload({"id": "clr13", "cat": "13", "title": "האירוע הסתיים", "data": ["ראשון לציון - מזרח"]})
    assert (a.threat_category, a.is_all_clear, a.is_pre_alert, a.map_color_hex) == ("all_clear", True, False, "#16A34A")
    rows = [{"alertDate": "2027-01-02 04:35:08", "title": "האירוע הסתיים", "data": f"עיר-{i}", "category": 13} for i in range(25)]
    rows.append({"alertDate": "2027-01-02 04:35:02", "title": "האירוע הסתיים", "data": "ראשון לציון - מזרח", "category": 13})
    rows.append({"alertDate": "2027-01-02 04:35:02", "title": "האירוע הסתיים", "data": "ראשון לציון - מערב", "category": 13})
    tr = httpx.MockTransport(lambda req: httpx.Response(200, json=rows if "History" in str(req.url) else []))
    poller = OrefAlertPoller(OrefClient(live_enabled=True, offline_fallback=False, transport=tr), state_db_path=":memory:")
    poller._history.appendleft(build_alert_from_payload({"id": "mem-1", "cat": "1", "title": "ירי רקטות", "data": ["תל אביב"], "alertDate": "2027-01-02 04:36:00"}))
    with TestClient(create_app(poller=poller)) as client:
        all_h = client.get("/api/v1/oref/history", params={"limit": 5}).json()
        assert all_h["count"] == 2 and all_h["alerts"][1]["is_all_clear"] is True and len(all_h["alerts"][1]["cities"]) == 27
        rl_h = client.get("/api/v1/oref/history", params={"city": "ראשון לציון", "limit": 5}).json()
        assert rl_h["count"] == 1 and set(rl_h["alerts"][0]["cities"]) == {"ראשון לציון - מזרח", "ראשון לציון - מערב"}

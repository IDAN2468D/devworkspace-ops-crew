"""Tests for Oref Prometheus /metrics endpoint and Telegram /oref command handler."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from services.notification_service.services.command_router_phase35 import (
    PHASE35_COMMANDS,
    handle_phase35_command,
)
from services.notification_service.services.oref_commands import (
    format_oref_html_card,
    handle_oref_command,
)
from services.oref_alerts_service.client import OrefClient
from services.oref_alerts_service.main import create_app
from services.oref_alerts_service.poller import OrefAlertPoller


def test_metrics_endpoint_exposes_prometheus_gauges_and_counters() -> None:
    client = OrefClient(live_enabled=False, offline_fallback=True)
    poller = OrefAlertPoller(client, state_db_path=":memory:")
    app = create_app(poller=poller)
    with TestClient(app) as http:
        resp = http.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    body = resp.text
    for metric in (
        "oref_polls_total",
        "oref_alerts_seen_total",
        "oref_alerts_dispatched_total",
        "oref_alerts_deduplicated_total",
        "oref_upstream_errors_total",
        "oref_active_alerts",
        "oref_poller_degraded",
        "oref_last_poll_age_seconds",
    ):
        assert metric in body


@pytest.mark.asyncio
async def test_metrics_increment_on_live_and_degraded_polls() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"\xef\xbb\xbf" + json.dumps({"id": "m-1", "title": "test", "data": ["תל אביב"]}).encode())

    def fail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, content=b"blocked")

    p_ok = OrefAlertPoller(OrefClient(live_enabled=True, offline_fallback=False, transport=httpx.MockTransport(ok_handler)), state_db_path=":memory:")
    await p_ok.poll_once()
    await p_ok.poll_once()
    txt = p_ok.metrics.render_prometheus()
    assert 'oref_polls_total{result="ok"} 2' in txt
    assert "oref_alerts_seen_total 1" in txt
    assert "oref_alerts_deduplicated_total 1" in txt
    assert "oref_active_alerts 1" in txt
    assert "oref_poller_degraded 0" in txt

    p_bad = OrefAlertPoller(OrefClient(live_enabled=True, offline_fallback=False, transport=httpx.MockTransport(fail_handler)), state_db_path=":memory:")
    await p_bad.poll_once()
    txt_bad = p_bad.metrics.render_prometheus()
    assert 'oref_polls_total{result="degraded"} 1' in txt_bad
    assert "oref_upstream_errors_total 1" in txt_bad
    assert "oref_poller_degraded 1" in txt_bad


def test_oref_command_registered_and_escapes_html() -> None:
    assert "/oref" in PHASE35_COMMANDS
    card = format_oref_html_card(
        "active",
        {"poller_state": "running", "alerts": [{"title": "<script>alert(1)</script>", "cities": ["ראשון <b>לציון</b>"]}]},
    )
    assert "<script>" not in card
    assert "&lt;script&gt;" in card
    assert "ראשון &lt;b&gt;לציון&lt;/b&gt;" in card


@pytest.mark.asyncio
async def test_oref_command_status_active_test_and_rbac() -> None:
    sent: list[tuple[str, str]] = []

    async def fake_send(chat_id: str, text: str, **kwargs: object) -> None:
        sent.append((chat_id, text))

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/status"):
            return httpx.Response(200, json={"poller_state": "running", "mode": "live", "live_enabled": True, "active_count": 0, "dedup_cache_size": 2, "target_cities": ["*"]})
        if path.endswith("/active"):
            return httpx.Response(200, json={"poller_state": "running", "alerts": []})
        if path.endswith("/subscriptions") and request.method == "POST":
            return httpx.Response(200, json={"subscriptions": ["ראשון לציון"]})
        if "/subscriptions/" in path and request.method == "DELETE":
            return httpx.Response(200, json={"subscriptions": ["*"]})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    r_status = await handle_oref_command("c1", "status", user_role="viewer", send_fn=fake_send, transport=transport)
    assert r_status["ok"] is True and r_status["type"] == "oref_status"
    assert "running" in sent[-1][1]

    r_denied = await handle_oref_command("c1", "add ראשון לציון", user_role="viewer", send_fn=fake_send, transport=transport)
    assert r_denied["ok"] is False and r_denied["status_code"] == 403

    r_add = await handle_oref_command("c1", "add ראשון לציון", user_role="admin", send_fn=fake_send, transport=transport)
    assert r_add["ok"] is True and r_add["data"]["subscriptions"] == ["ראשון לציון"]

    r_rem = await handle_oref_command("c1", "remove ראשון לציון", user_role="admin", send_fn=fake_send, transport=transport)
    assert r_rem["ok"] is True and r_rem["data"]["subscriptions"] == ["*"]

    r_test = await handle_oref_command("c1", "test", user_role="viewer", send_fn=fake_send, transport=transport)
    assert r_test["ok"] is True and r_test["type"] == "oref_test"
    assert "לא אזעקת אמת" in sent[-1][1]

    r_router = await handle_phase35_command("/oref", "c1", "test", fake_send, user_role="viewer")
    assert r_router["ok"] is True and r_router["type"] == "oref_test"


def test_telegram_polling_allows_oref_callback_prefix() -> None:
    from pathlib import Path

    src = Path("services/notification_service/routers/telegram_polling.py").read_text(encoding="utf-8")
    assert '"oref_cmd:"' in src


@pytest.mark.asyncio
async def test_poller_includes_calm_voice_text_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.oref_alerts_service import poller as poller_mod
    from shared.schemas_phase44_oref import OrefAlert

    captured: list[dict[str, object]] = []

    class FakeAsyncClient:
        def __init__(self, *args: object, **kwargs: object) -> None: pass
        async def __aenter__(self) -> FakeAsyncClient: return self
        async def __aexit__(self, *args: object) -> None: pass
        async def post(self, url: str, json: dict[str, object] | None = None) -> httpx.Response:
            captured.append(dict(json or {}))
            return httpx.Response(200, json={"dispatched": 1})

    monkeypatch.setattr(poller_mod.httpx, "AsyncClient", FakeAsyncClient)
    p = OrefAlertPoller(OrefClient(live_enabled=False), notify_enabled=True, voice_alerts_enabled=True, state_db_path=":memory:")
    await p._dispatch_notification(OrefAlert(id="v-1", title="ירי רקטות", desc="היכנסו למרחב מוגן", cities=["ראשון לציון"]))
    assert len(captured) == 1
    assert "voice_text" in captured[0]
    assert "ראשון לציון" in str(captured[0]["voice_text"])
    assert captured[0]["channels"] == ["telegram"]
    assert captured[0]["map_cities"] == ["ראשון לציון"]


def test_resolve_city_coords_and_render_map_png() -> None:
    from services.notification_service.services.oref_map import render_oref_map_png
    from shared.oref_map_coords import resolve_city_coords

    assert resolve_city_coords("ראשון לציון") is not None
    assert resolve_city_coords("ראשון לציון - מרכז")[2] == "Rishon LeZion"  # type: ignore[index]
    assert resolve_city_coords("תל אביב - דרום העיר ויפו")[2] == "Tel Aviv"  # type: ignore[index]
    assert resolve_city_coords("אין-כזה-יישוב-12345") is None

    png_calm = render_oref_map_png(alert_cities=[], subscribed_cities=["*"])
    png_alert = render_oref_map_png(alert_cities=["ראשון לציון - מרכז", "תל אביב - מרכז"], subscribed_cities=["ראשון לציון"])
    assert png_calm[:8] == b"\x89PNG\r\n\x1a\n" and len(png_calm) > 5000
    assert png_alert[:8] == b"\x89PNG\r\n\x1a\n" and len(png_alert) > 5000


@pytest.mark.asyncio
async def test_oref_map_subcommand() -> None:
    sent: list[tuple[str, str]] = []

    async def fake_send(chat_id: str, text: str, **kwargs: object) -> None:
        sent.append((chat_id, text))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/active"):
            return httpx.Response(200, json={"mode": "live", "alerts": [{"cities": ["אשדוד", "ראשון לציון - מרכז"]}]})
        if request.url.path.endswith("/subscriptions"):
            return httpx.Response(200, json={"subscriptions": ["ראשון לציון"]})
        return httpx.Response(404)

    res = await handle_oref_command("c1", "map", user_role="viewer", send_fn=fake_send, transport=httpx.MockTransport(handler))
    assert res["ok"] is True and res["type"] == "oref_map"
    assert res["map"]["bytes"] > 5000
    assert "מפת אזורי התרעה" in sent[-1][1]

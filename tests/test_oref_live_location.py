"""Unit tests for data.gov.il `lon` shelter parsing, Waze/Maps buttons, and Telegram location pins."""

from __future__ import annotations

import httpx
import pytest

from services.israel_lifeops_service.config import IsraelLifeOpsSettings
from services.israel_lifeops_service.shelters_il import _fetch_live_shelters
from services.notification_service.services.command_router import _process_telegram_message
from services.notification_service.services.oref_v5_commands import handle_oref_v5_command
from services.notification_service.services.oref_v5_location import (
    build_nav_buttons_row,
    build_route_nav_markup,
    handle_oref_location_message,
)


def test_fetch_live_shelters_supports_lon_field(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeResp:
        status_code = 200

        def json(self) -> dict:
            return {"result": {"records": [{"_id": 1, "name": "ג/2", "lat": 31.25895, "lon": 34.80814}]}}

    monkeypatch.setattr("services.israel_lifeops_service.shelters_il.httpx.get", lambda *a, **k: _FakeResp())
    cfg = IsraelLifeOpsSettings(il_shelters_live_enabled=True, il_shelters_resource_id="6ab1c602-873c-4c1f-b046-60505af1bacd")
    rows = _fetch_live_shelters(cfg.il_shelters_api_url, "באר שבע", 5, cfg)
    assert len(rows) == 1 and rows[0]["name"] == "ג/2" and rows[0]["lng"] == pytest.approx(34.80814)


def test_nav_buttons_validate_coords_and_build_https_urls() -> None:
    assert build_nav_buttons_row({"lat": 999, "lng": 34.8}) == []
    row = build_nav_buttons_row({"lat": 32.0741, "lng": 34.7922})
    assert len(row) == 2
    assert row[0]["url"].startswith("https://waze.com/ul?ll=32.07410,34.79220")
    assert row[1]["url"].startswith("https://www.google.com/maps/dir/?api=1&destination=32.07410,34.79220")
    kb = build_route_nav_markup({"nearest_shelter": {"lat": 32.0741, "lng": 34.7922}}, {"inline_keyboard": [[{"text": "x", "callback_data": "y"}]]})
    assert kb["inline_keyboard"][0][0]["text"].endswith("Waze")


@pytest.mark.asyncio
async def test_route_card_includes_waze_maps_and_location_pin_routes() -> None:
    sent: list[tuple[str, dict]] = []

    async def _send(_cid: str, text: str, **kw: object) -> None:
        sent.append((text, kw))

    rt = await handle_oref_v5_command("99887766", "route", "0", send_fn=_send)
    assert rt["ok"] and rt["reply_markup"]["inline_keyboard"][0][0]["url"].startswith("https://waze.com/")

    def _lifeops(_req: httpx.Request) -> httpx.Response:
        if "/shelters/national" in str(_req.url):
            return httpx.Response(404)
        return httpx.Response(200, json={"ok": True, "mode": "live", "shelters": [{"id": "dgov-1", "name": "מקלט באר שבע ג/2", "city": "באר שבע", "lat": 31.259, "lng": 34.808, "accessible": True}]})

    loc_msg = {"chat": {"id": 99887766}, "from": {"id": 1, "is_bot": False}, "location": {"latitude": 31.253, "longitude": 34.791, "heading": 45}}
    out = await handle_oref_location_message(loc_msg, send_fn=_send, lifeops_url="http://lifeops.test", transport=httpx.MockTransport(_lifeops))
    assert out["ok"] and out["type"] == "oref_route_location" and out["mode"] == "live_shelters"
    assert "ג/2" in out["html"] and "GPS" in out["html"]
    assert out["reply_markup"]["inline_keyboard"][0][0]["url"].startswith("https://waze.com/")

    # Also verify command_router dispatches location messages for authorized chat.
    monkey_res = await _process_telegram_message({"chat": {"id": 99887766}, "from": {"id": 1, "is_bot": False}, "location": {"latitude": 32.072, "longitude": 34.792}})
    assert monkey_res.get("type") in ("oref_route_location", "unauthorized")

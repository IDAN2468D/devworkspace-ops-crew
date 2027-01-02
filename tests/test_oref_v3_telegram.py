"""Unit tests for Phase 47 Telegram v3 subcommands and callbacks."""

from __future__ import annotations

import asyncio

import httpx

from services.notification_service.services.oref_commands import handle_oref_command
from services.notification_service.services.oref_v3_commands import (
    handle_checkin_callback,
    handle_oref_v3_command,
)


def test_shelter_command_and_navigation_links() -> None:
    sent: list[str] = []

    async def fake_send(_cid: str, text: str, **_kw: object) -> None:
        sent.append(text)

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/api/v1/lifeops/shelters"
        return httpx.Response(200, json={
            "ok": True,
            "shelters": [
                {"name": "מקלט <script>101</script>", "address": "אבן גבירול 50", "lat": 32.0808, "lng": 34.7810, "distance_m": 240, "accessible": True},
            ],
        })

    res = asyncio.run(handle_oref_command("123456", "shelter תל אביב", send_fn=fake_send, transport=httpx.MockTransport(handler)))
    assert res["ok"] is True and res["type"] == "oref_shelter"
    msg = sent[0]
    assert "<script>" not in msg and "&lt;script&gt;" in msg
    assert "https://www.google.com/maps/dir/?api=1&destination=32.08080,34.78100" in msg
    assert "https://waze.com/ul?ll=32.08080,34.78100&navigate=yes" in msg
    assert "נגיש" in msg


def test_shelter_unavailable_fallback_degrades_safely() -> None:
    sent: list[str] = []

    async def fake_send(_cid: str, text: str, **_kw: object) -> None:
        sent.append(text)

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"ok": False})

    res = asyncio.run(handle_oref_v3_command("123456", "shelter", "חיפה", send_fn=fake_send, transport=httpx.MockTransport(handler)))
    assert res["ok"] is False and res["status_code"] == 503
    assert "https://www.oref.org.il" in sent[0]


def test_playbook_corridor_and_checkin_callback_pii_masked() -> None:
    sent: list[str] = []

    async def fake_send(_cid: str, text: str, **_kw: object) -> None:
        sent.append(text)

    pb = asyncio.run(handle_oref_command("998877", "playbook earthquake", send_fn=fake_send))
    assert pb["ok"] is True and pb["type"] == "oref_playbook"
    assert "רעידת אדמה" in sent[-1]

    def cor_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/oref/corridor":
            return httpx.Response(200, json={"corridor_risk": "elevated", "airport_status": "clear", "guidance_he": "עקבו אחר הנחיות."})
        return httpx.Response(200, json={"counts": {"safe": 1, "in_shelter": 0, "need_help": 0, "pending": 3}})

    cor = asyncio.run(handle_oref_command("998877", "corridor תל אביב", send_fn=fake_send, transport=httpx.MockTransport(cor_handler)))
    assert cor["ok"] is True and "elevated" in sent[-1]

    denied = asyncio.run(handle_oref_command("998877", "geo תל אביב 2", user_role="viewer", send_fn=fake_send, transport=httpx.MockTransport(cor_handler)))
    assert denied["ok"] is False and denied["status_code"] == 403

    chk = asyncio.run(handle_checkin_callback("998877", "chk_1234", "safe", user_id="11223344", send_fn=fake_send, transport=httpx.MockTransport(cor_handler)))
    assert chk["ok"] is True and "****3344" in sent[-1] and "11223344" not in sent[-1]

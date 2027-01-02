"""Unit tests for Hebrew RSS news alerts (`/oref news`) and anti-spam poller."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from services.notification_service.services.oref_commands import handle_oref_command
from services.notification_service.services.oref_news import (
    MAX_FEED_BYTES,
    NEWS_DISCLAIMER,
    fetch_news_digest,
    format_news_html_card,
    handle_oref_news_command,
    parse_feeds_config,
    parse_rss_xml,
)
from services.notification_service.services.oref_news_poller import (
    get_news_poller_status,
    poll_news_once,
    reset_news_poller_state,
)

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Feed</title>
<item>
  <title>הנחיות פיקוד העורף מעודכנות במרכז</title>
  <link>https://www.ynet.co.il/news/article/abc123?utm=1</link>
  <pubDate>Sat, 02 Jan 2027 15:00:00 +0000</pubDate>
</item>
<item>
  <title>מבצע חדש בחנות הירקות</title>
  <link>https://www.ynet.co.il/food/article/veg999</link>
  <pubDate>Sat, 02 Jan 2027 15:01:00 +0000</pubDate>
</item>
<item>
  <title>יירוט טיל מאיראן &lt;script&gt;alert(1)&lt;/script&gt;</title>
  <link>https://www.maariv.co.il/news/sec-777</link>
  <pubDate>Sat, 02 Jan 2027 15:02:00 +0000</pubDate>
</item>
</channel></rss>""".encode()

DUP_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item>
  <title>הנחיות פיקוד העורף מעודכנות במרכז</title>
  <link>https://www.ynet.co.il/news/article/abc123</link>
  <pubDate>Sat, 02 Jan 2027 15:00:00 +0000</pubDate>
</item>
</channel></rss>""".encode()


def _make_cfg(**overrides):
    base = {
        "telegram_chat_id": "123456",
        "oref_news_auto_enabled": False,
        "oref_news_poll_interval_seconds": 900,
        "oref_news_max_items": 6,
        "oref_news_feeds_json": json.dumps([
            {"name": "Ynet", "url": "https://www.ynet.co.il/rss1.xml"},
            {"name": "Maariv", "url": "https://www.maariv.co.il/rss2.xml"},
        ]),
        "oref_news_keywords": "",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_parse_rss_rejects_xxe_and_oversized():
    with pytest.raises(ValueError):
        parse_rss_xml(b'<!DOCTYPE foo [<!ENTITY xxe "bar">]><rss/>', "bad")
    with pytest.raises(ValueError):
        parse_rss_xml(b"<rss>" + b"a" * (MAX_FEED_BYTES + 10) + b"</rss>", "big")


def test_parse_feeds_rejects_http_scheme():
    raw = json.dumps([
        {"name": "BadHTTP", "url": "http://example.com/rss.xml"},
        {"name": "GoodHTTPS", "url": "https://example.com/rss.xml"},
    ])
    feeds = parse_feeds_config(raw)
    assert feeds == [{"name": "GoodHTTPS", "url": "https://example.com/rss.xml"}]


@pytest.mark.asyncio
async def test_fetch_dedup_filter_and_xss_escape():
    def handler(req: httpx.Request) -> httpx.Response:
        if "rss1.xml" in str(req.url):
            return httpx.Response(200, content=SAMPLE_RSS)
        return httpx.Response(200, content=DUP_RSS)

    transport = httpx.MockTransport(handler)
    cfg = _make_cfg()
    sec = await fetch_news_digest(settings_obj=cfg, mode="security", transport=transport)
    assert sec["sources_ok"] == 2 and sec["sources_failed"] == 0
    assert len(sec["items"]) == 2  # duplicate dropped, veg item filtered out
    card = format_news_html_card(sec)
    assert "<script>" not in card
    assert NEWS_DISCLAIMER in card

    all_d = await fetch_news_digest(settings_obj=cfg, mode="all", transport=transport)
    assert len(all_d["items"]) == 3

    q_d = await fetch_news_digest(settings_obj=cfg, mode="query", query="איראן", transport=transport)
    assert len(q_d["items"]) == 1 and "איראן" in q_d["items"][0]["title"]


@pytest.mark.asyncio
async def test_command_contract_rbac_and_oref_routing():
    reset_news_poller_state()
    sent: list[str] = []

    async def fake_send(_chat: str, text: str, **_kw):
        sent.append(text)

    transport = httpx.MockTransport(lambda _r: httpx.Response(200, content=SAMPLE_RSS))
    cfg = _make_cfg()
    res = await handle_oref_news_command("12345", "", send_fn=fake_send, settings_obj=cfg, transport=transport)
    assert res["ok"] is True and res["type"] == "oref_news" and res["items_count"] == 2
    assert "פיקוד העורף" in sent[-1]

    forbidden = await handle_oref_news_command("12345", "on", user_role="viewer", send_fn=fake_send, settings_obj=cfg)
    assert forbidden == {"ok": False, "source": "telegram", "type": "oref_news_forbidden", "status_code": 403}

    allowed = await handle_oref_news_command("12345", "on", user_role="operator", send_fn=fake_send, settings_obj=cfg)
    assert allowed["ok"] is True and get_news_poller_status(cfg)["enabled"] is True
    off = await handle_oref_news_command("12345", "off", user_role="admin", send_fn=fake_send, settings_obj=cfg)
    assert off["ok"] is True and get_news_poller_status(cfg)["enabled"] is False

    routed = await handle_oref_command("12345", "news status", send_fn=fake_send, transport=transport)
    assert routed["ok"] is True and routed["type"] == "oref_news" and routed["mode"] == "status"
    reset_news_poller_state()


@pytest.mark.asyncio
async def test_poller_seeds_silently_then_sends_only_new():
    reset_news_poller_state()
    sent: list[str] = []
    phase = {"n": 0}

    new_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
    <item>
      <title>התרעה באזור הצפון בעקבות ירי רקטות</title>
      <link>https://www.ynet.co.il/news/article/new999</link>
      <pubDate>Sat, 02 Jan 2027 15:15:00 +0000</pubDate>
    </item>
    </channel></rss>""".encode()

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=SAMPLE_RSS if phase["n"] == 0 else new_rss)

    async def fake_send(_chat: str, text: str, **_kw):
        sent.append(text)

    cfg = _make_cfg(oref_news_feeds_json=json.dumps([{"name": "Ynet", "url": "https://www.ynet.co.il/rss1.xml"}]))
    first = await poll_news_once(settings_obj=cfg, send_fn=fake_send, transport=httpx.MockTransport(handler))
    assert first["action"] == "seeded" and first["sent_count"] == 0 and len(sent) == 0

    phase["n"] = 1
    second = await poll_news_once(settings_obj=cfg, send_fn=fake_send, transport=httpx.MockTransport(handler))
    assert second["action"] == "sent" and second["sent_count"] == 1 and len(sent) == 1
    assert "רקטות" in sent[0]

    third = await poll_news_once(settings_obj=cfg, send_fn=fake_send, transport=httpx.MockTransport(handler))
    assert third["action"] == "no_new_items" and third["sent_count"] == 0 and len(sent) == 1
    reset_news_poller_state()

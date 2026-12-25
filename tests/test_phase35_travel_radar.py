"""Offline tests for Phase 35B: TravelDealOpsAgent (#41), MCP #79 & Telegram /trip."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import pytest

from services.israel_lifeops_service.travel_tlv_radar import (
    TLVTravelWatchStore,
    build_packing_checklist,
    compute_total_ils,
    search_tlv_deals,
)
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_travel_tlv import tlv_travel_deal_radar
from services.notification_service.services.command_router import _dispatch_slash_command
from services.notification_service.services.trip_commands import handle_trip_command
from services.ops_agent_service.agents_travel_tlv import build_travel_deal_ops_agent
from services.ops_agent_service.domain_router import build_domain_members, classify_domains
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from shared.events_topics import ALL_TOPICS, TOPIC_TRAVEL_TLV_PRICE_DROP
from shared.rbac import check_mcp_tool_permission
from shared.schemas_phase35_travel import ALLOWED_BOOKING_HOSTS


def test_door_to_door_ils_calculation_and_allowlisted_urls() -> None:
    assert compute_total_ils(180.0, 45.0, 3.70) == 832.5
    store = TLVTravelWatchStore(":memory:")
    res = search_tlv_deals("ATH", base_usd=180.0, baggage_usd=45.0, fx_rate=3.70, tenant_id="t1", store=store)
    assert res.total_ils == 832.5
    assert res.read_only is True
    assert res.auto_booking is False
    assert res.untrusted_source == "tlv_travel"
    assert len(res.offers) >= 1
    for offer in res.offers:
        parsed = urlparse(offer.booking_url)
        assert parsed.scheme == "https"
        assert (parsed.hostname or "").lower() in ALLOWED_BOOKING_HOSTS


def test_watchlist_crud_tenant_isolation_and_price_drop(tmp_path: Path) -> None:
    store = TLVTravelWatchStore(tmp_path / "travel.db")
    w1 = store.add_watch("ATH", target_ils=900.0, tenant_id="tenant_a")
    store.add_watch("FCO", target_ils=1200.0, tenant_id="tenant_b")

    a_list = store.list_watches(tenant_id="tenant_a")
    b_list = store.list_watches(tenant_id="tenant_b")
    assert len(a_list) == 1 and a_list[0].destination == "ATH"
    assert len(b_list) == 1 and b_list[0].destination == "FCO"

    # Cross-tenant delete must fail
    assert store.remove_watch(w1.watch_id, tenant_id="tenant_b") is False
    assert len(store.list_watches(tenant_id="tenant_a")) == 1

    hit = search_tlv_deals("ATH", base_usd=180.0, baggage_usd=45.0, fx_rate=3.70, tenant_id="tenant_a", store=store)
    assert hit.price_drop_alert is True
    assert store.list_watches(tenant_id="tenant_a")[0].price_drop_alert is True

    assert store.remove_watch(w1.watch_id, tenant_id="tenant_a") is True
    assert store.list_watches(tenant_id="tenant_a") == []


def test_packing_list_rome_winter() -> None:
    pack = build_packing_checklist("Rome", days=5, season="winter", tenant_id="default")
    assert pack.destination == "Rome" and pack.days == 5 and pack.season == "winter"
    assert pack.read_only is True and pack.auto_booking is False
    assert any("coat" in item.lower() for item in pack.items)
    assert any("מעיל" in item for item in pack.items_he)


def test_mcp_tool_79_viewer_allowed_and_actions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IL_TRAVEL_DB_PATH", str(tmp_path / "mcp_travel.db"))
    monkeypatch.setenv("ISRAEL_LIFEOPS_ENABLED", "false")
    assert len(TOOL_REGISTRY) == 84
    assert "tlv_travel_deal_radar" in TOOL_REGISTRY
    assert TOPIC_TRAVEL_TLV_PRICE_DROP in ALL_TOPICS
    assert check_mcp_tool_permission("viewer", "tlv_travel_deal_radar") is True
    assert check_tool_role_permission("viewer", "tlv_travel_deal_radar", {"action": "search"}) is True
    assert check_tool_role_permission("viewer", "tlv_travel_deal_radar", {"action": "packing_list"}) is True

    srch = tlv_travel_deal_radar(
        action="search", destination="ATH", base_usd=180.0, baggage_usd=45.0, fx_rate=3.70, tenant_id="tv1",
    )
    assert srch["ok"] is True and srch["total_ils"] == 832.5
    assert srch["read_only"] is True and srch["auto_booking"] is False
    assert srch["untrusted_source"] == "tlv_travel"

    w = tlv_travel_deal_radar(action="watch", destination="FCO", target_ils=1100.0, tenant_id="tv1")
    assert w["ok"] is True and w["read_only"] is True and w["auto_booking"] is False
    assert tlv_travel_deal_radar(action="list_watches", tenant_id="tv1")["count"] == 1
    assert tlv_travel_deal_radar(action="list_watches", tenant_id="tv2")["count"] == 0

    pk = tlv_travel_deal_radar(action="packing_list", destination="Rome", days=5, season="winter")
    assert pk["ok"] is True and pk["read_only"] is True and pk["auto_booking"] is False
    assert len(pk["items_he"]) >= 5

    bad = tlv_travel_deal_radar(action="book_flight_now", destination="ATH")
    assert bad["ok"] is False and bad["status_code"] == 400 and bad["auto_booking"] is False


def test_travel_domain_routing_and_agent_builder() -> None:
    domains = classify_domains("מצא דיל טיסה מנתבג ורשימת אריזה tlv")
    assert "lifestyle" in domains or "israel_lifeops" in domains
    from agno.models.google import Gemini

    def _mk() -> Gemini:
        return Gemini(id="gemini-3.5-flash-lite", api_key=None)

    agent = build_travel_deal_ops_agent(_mk())
    assert agent.name == "TravelDealOpsAgent"
    members = build_domain_members(["lifestyle"], MCPToolBundle(), _mk)
    assert any(m.name == "TravelDealOpsAgent" for m in members)


@pytest.mark.asyncio
async def test_telegram_trip_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IL_TRAVEL_DB_PATH", str(tmp_path / "tg_travel.db"))
    monkeypatch.setenv("ISRAEL_LIFEOPS_ENABLED", "false")
    sent: list[str] = []

    async def _fake_send(_chat_id: str, text: str, **_kw: object) -> None:
        sent.append(text)

    r_s = await _dispatch_slash_command("chat-1", "/trip search ATH 180 45", _fake_send)
    assert r_s["ok"] is True and r_s["result"]["total_ils"] == 832.5
    assert r_s["read_only"] is True and r_s["auto_booking"] is False

    r_p = await _dispatch_slash_command("chat-1", "/trip pack Rome 5 winter", _fake_send)
    assert r_p["ok"] is True and r_p["read_only"] is True and r_p["auto_booking"] is False

    r_w = await handle_trip_command("chat-1", "watch ATH 900", tenant_id="default", user_role="developer", send_fn=_fake_send)
    assert r_w["ok"] is True
    r_l = await handle_trip_command("chat-1", "list", tenant_id="default", send_fn=_fake_send)
    assert r_l["ok"] is True and len(r_l["watches"]) >= 1

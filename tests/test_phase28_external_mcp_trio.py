"""Unit & integration tests for Phase 28 External MCP Trio (#66-#68)."""

from __future__ import annotations

import pytest

from services.hitl_service.policy_engine import HITLPolicyEngine, RiskLevel
from services.mcp_server_service import server as mcp_server
from services.mcp_server_service.tools_calcom import calcom_scheduling_bridge
from services.mcp_server_service.tools_exa_scout import exa_deep_tech_scout
from services.mcp_server_service.tools_notebooklm import notebooklm_research_query
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.notification_service.services import phase28_commands, telegram_client
from services.ops_agent_service.mcp_connectors_phase28 import sanitize_https_url
from shared.events_topics import (
    ALL_TOPICS,
    TOPIC_MCP_CALCOM_BOOKING_REQUESTED,
    TOPIC_MCP_EXA_SCOUTED,
    TOPIC_MCP_NOTEBOOKLM_QUERIED,
)
from shared.rbac import check_tool_rbac


def test_registry_topics_and_hitl_policy_phase28() -> None:
    assert len(TOOL_REGISTRY) == 74
    for name in ("notebooklm_research_query", "exa_deep_tech_scout", "calcom_scheduling_bridge"):
        assert name in TOOL_REGISTRY
    for topic in (TOPIC_MCP_NOTEBOOKLM_QUERIED, TOPIC_MCP_EXA_SCOUTED, TOPIC_MCP_CALCOM_BOOKING_REQUESTED):
        assert topic in ALL_TOPICS
    assert check_tool_role_permission("viewer", "notebooklm_research_query") is True
    assert check_tool_role_permission("viewer", "exa_deep_tech_scout") is True
    assert check_tool_role_permission("viewer", "calcom_scheduling_bridge") is False
    assert check_tool_role_permission("operator", "calcom_scheduling_bridge") is True
    assert check_tool_rbac("developer", "calcom_scheduling_bridge", trigger_source="webhook")[0] is False

    engine = HITLPolicyEngine()
    ev = engine.evaluate("calcom_book_meeting", auto_approve=True)
    assert ev.risk_level is RiskLevel.HIGH and ev.auto_approve_allowed is False
    assert ev.ttl_seconds == 900 and ev.block_reason is not None


def test_notebooklm_query_fallback_pii_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    monkeypatch.delenv("MCP_NOTEBOOKLM_URL", raising=False)
    monkeypatch.setenv("MCP_NOTEBOOKLM_TOKEN", "nb_secret_token_9999")
    events: list[dict] = []
    res = notebooklm_research_query(
        query="Explain OpenSpec human gate for 123456789 dana@example.com nb_secret_token_9999",
        tenant_id="tenant-a", role="viewer", event_sink=events,
    )
    assert res["ok"] is True and res["read_only"] is True and res["wrapped_untrusted"] is True
    assert "<untrusted_data" in res["answer"] and len(res["citations"]) >= 1
    assert "123456789" not in str(res) and "dana@example.com" not in str(res) and "nb_secret_token_9999" not in str(res)
    assert len(events) == 1 and events[0]["topic"] == TOPIC_MCP_NOTEBOOKLM_QUERIED
    assert "123456789" not in str(events[0])

    bad = notebooklm_research_query(query="   ", role="viewer")
    assert bad["ok"] is False and bad["status_code"] == 422 and bad["error_code"] == "INVALID_QUERY"

    monkeypatch.setenv("OFFLINE_FALLBACK", "false")
    unavail = notebooklm_research_query(query="OpenSpec", role="viewer")
    assert unavail["ok"] is False and unavail["status_code"] == 503 and unavail["error_code"] == "UPSTREAM_UNAVAILABLE"


def test_exa_scout_bounds_https_only_and_zero_secret_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    monkeypatch.delenv("MCP_EXA_URL", raising=False)
    monkeypatch.setenv("EXA_API_KEY", "exa_live_secret_value_abc")
    events: list[dict] = []
    res = exa_deep_tech_scout(
        query="FastAPI MCP streamable HTTP 2026 exa_live_secret_value_abc",
        max_results=3, include_domains=["fastapi.tiangolo.com"],
        role="viewer", event_sink=events,
    )
    assert res["ok"] is True and res["read_only"] is True and res["wrapped_untrusted"] is True
    assert len(res["hits"]) == 3 and all(h["url"].startswith("https://") for h in res["hits"])
    assert "exa_live_secret_value_abc" not in str(res) and "exa_live_secret_value_abc" not in str(events)
    assert len(events) == 1 and events[0]["topic"] == TOPIC_MCP_EXA_SCOUTED

    assert sanitize_https_url("javascript:alert(1)") == ""
    assert sanitize_https_url("http://insecure.example.com") == ""
    assert sanitize_https_url("file:///etc/passwd") == ""
    assert sanitize_https_url("https://docs.python.org/3/") == "https://docs.python.org/3/"

    bad_max = exa_deep_tech_scout(query="kubernetes", max_results=50, role="viewer")
    assert bad_max["ok"] is False and bad_max["status_code"] == 422 and bad_max["error_code"] == "INVALID_MAX_RESULTS"
    bool_max = exa_deep_tech_scout(query="kubernetes", max_results=True, role="viewer")
    assert bool_max["ok"] is False and bool_max["error_code"] == "INVALID_MAX_RESULTS"


def test_calcom_slots_and_strict_hitl_booking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    monkeypatch.delenv("CALCOM_API_KEY", raising=False)
    slots_res = calcom_scheduling_bridge(
        action="slots", date_from="2026-12-25", date_to="2026-12-27", role="operator",
    )
    assert slots_res["ok"] is True and slots_res["read_only"] is True and len(slots_res["slots"]) >= 1

    events: list[dict] = []
    book_res = calcom_scheduling_bridge(
        action="book", slot_start="2026-12-25T10:00:00Z",
        attendee_name="Dana", attendee_email="dana@example.com", attendee_phone="050-1234567",
        role="operator", event_sink=events,
    )
    assert book_res["ok"] is True and book_res["hitl_required"] is True and book_res["booked"] is False
    assert book_res["approval_action"] == "calcom_book_meeting" and book_res["allow_auto_approve"] is False
    assert book_res["risk_level"] == "HIGH" and book_res["pii_redacted"] is True
    assert "dana@example.com" not in str(events) and "050-1234567" not in str(events)
    assert len(events) == 1 and events[0]["topic"] == TOPIC_MCP_CALCOM_BOOKING_REQUESTED

    bad_act = calcom_scheduling_bridge(action="delete_all", role="operator")
    assert bad_act["ok"] is False and bad_act["status_code"] == 400 and bad_act["error_code"] == "INVALID_ACTION"

    denied = calcom_scheduling_bridge(action="book", slot_start="2026-12-25T10:00:00Z", role="viewer")
    assert denied["ok"] is False and denied["status_code"] == 403 and denied["error_code"] == "FORBIDDEN"


def test_calcom_v2_slots_live_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.ops_agent_service import mcp_connectors_phase28 as conn

    monkeypatch.setenv("OFFLINE_FALLBACK", "false")
    monkeypatch.setenv("MCP_CALCOM_URL", "https://api.cal.com/v2")
    monkeypatch.setenv("CALCOM_API_KEY", "cal_test_key_123456")

    def fake_http(method: str, url: str, **_kwargs: object) -> dict:
        if url.endswith("/event-types"):
            return {"data": [{"id": 8411928, "slug": "30min", "lengthInMinutes": 30}]}
        assert url.endswith("/slots") and method == "GET"
        return {"data": {"2026-12-25": [{"start": "2026-12-25T07:00:00.000Z"}]}}

    monkeypatch.setattr(conn, "_safe_http", fake_http)
    res = calcom_scheduling_bridge(action="slots", date_from="2026-12-25", date_to="2026-12-27", role="operator")
    assert res["ok"] is True and res["mode"] == "live_v2_api" and len(res["slots"]) == 1
    assert res["slots"][0]["start"] == "2026-12-25T07:00:00.000Z"
    assert res["slots"][0]["end"] == "2026-12-25T07:30:00Z"


@pytest.mark.asyncio
async def test_phase28_tenant_binding_and_telegram_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    monkeypatch.setattr(mcp_server.settings, "auth_required", True)
    for tool_name, kwargs in (
        ("notebooklm_research_query", {"query": "test", "tenant_id": "tenant-b"}),
        ("exa_deep_tech_scout", {"query": "test", "tenant_id": "tenant-b"}),
        ("calcom_scheduling_bridge", {"action": "slots", "date_from": "2026-12-25", "date_to": "2026-12-26", "tenant_id": "tenant-b"}),
    ):
        with pytest.raises(Exception) as exc_info:
            await mcp_server._invoke_tool(tool_name, kwargs, role="developer", tenant_id="tenant-a")
        assert getattr(exc_info.value, "status_code", 0) == 403

    sent: list[str] = []

    async def fake_send(_chat_id: str, text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(telegram_client.settings, "telegram_chat_id", "")
    assert (await phase28_commands.handle_nb_command("1", "ask OpenSpec gate", send_fn=fake_send))["ok"] is True
    assert "NotebookLM" in sent[-1]
    assert (await phase28_commands.handle_nb_command("1", "bad", send_fn=fake_send))["status_code"] == 422
    assert (await phase28_commands.handle_scout_command("1", "FastAPI MCP", send_fn=fake_send))["ok"] is True
    assert "https://" in sent[-1]
    assert (await phase28_commands.handle_cal_command("1", "slots 2026-12-25 2026-12-27", send_fn=fake_send))["ok"] is True
    book_tg = await phase28_commands.handle_cal_command("1", "book 2026-12-25T10:00:00Z intro-30min", send_fn=fake_send)
    assert book_tg["ok"] is True and book_tg["result"]["booked"] is False and book_tg["result"]["hitl_required"] is True
    assert (await phase28_commands.handle_cal_command("1", "delete", send_fn=fake_send))["status_code"] == 400

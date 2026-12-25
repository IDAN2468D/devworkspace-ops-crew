"""Unit & integration tests for NotebookLM v2 workspace actions (MCP #69, Phase 29)."""

from __future__ import annotations

import pytest

from services.hitl_service.policy_engine import HITLPolicyEngine, RiskLevel
from services.mcp_server_service import server as mcp_server
from services.mcp_server_service.tools_notebooklm_v2 import notebooklm_workspace_actions
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.notification_service.services import phase28_commands, telegram_client
from shared.events_topics import ALL_TOPICS, TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED
from shared.rbac import check_tool_rbac


def test_registry_topic_rbac_and_hitl_policies_phase29() -> None:
    assert len(TOOL_REGISTRY) == 74
    assert "notebooklm_workspace_actions" in TOOL_REGISTRY
    assert TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED in ALL_TOPICS

    assert check_tool_role_permission("viewer", "notebooklm_workspace_actions", {"action": "list"}) is True
    assert check_tool_role_permission("viewer", "notebooklm_workspace_actions", {"action": "add_source"}) is False
    assert check_tool_role_permission("viewer", "notebooklm_workspace_actions", {"action": "audio"}) is False
    assert check_tool_role_permission("viewer", "notebooklm_workspace_actions", {"action": "note"}) is False
    assert check_tool_role_permission("operator", "notebooklm_workspace_actions", {"action": "add_source"}) is True
    assert check_tool_role_permission("developer", "notebooklm_workspace_actions", {"action": "note"}) is True
    assert check_tool_rbac("developer", "notebooklm_workspace_actions", trigger_source="webhook")[0] is False

    engine = HITLPolicyEngine()
    for action_name, expected_risk in (
        ("notebooklm_add_source", RiskLevel.HIGH),
        ("notebooklm_generate_audio", RiskLevel.HIGH),
        ("notebooklm_save_note", RiskLevel.MEDIUM),
    ):
        ev = engine.evaluate(action_name, auto_approve=True)
        assert ev.risk_level is expected_risk
        assert ev.auto_approve_allowed is False
        assert ev.ttl_seconds == 900
        assert ev.block_reason is not None


def test_list_notebooks_read_only_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    monkeypatch.delenv("MCP_NOTEBOOKLM_URL", raising=False)
    res = notebooklm_workspace_actions(action="list", tenant_id="tenant-a", role="viewer")
    assert res["ok"] is True and res["read_only"] is True and res["wrapped_untrusted"] is True
    assert len(res["notebooks"]) >= 1
    first = res["notebooks"][0]
    assert {"notebook_id", "title", "source_count"}.issubset(first.keys())
    assert "<untrusted_data" in first["title"]

    monkeypatch.setenv("OFFLINE_FALLBACK", "false")
    unavail = notebooklm_workspace_actions(action="list", tenant_id="tenant-a", role="viewer")
    assert unavail["ok"] is False and unavail["status_code"] == 503 and unavail["error_code"] == "UPSTREAM_UNAVAILABLE"


def test_add_source_hitl_gate_and_https_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    events: list[dict] = []
    ok_res = notebooklm_workspace_actions(
        action="add_source",
        notebook_id="nb-1",
        source_url="https://fastapi.tiangolo.com/tutorial/",
        role="operator",
        event_sink=events,
    )
    assert ok_res["ok"] is True and ok_res["hitl_required"] is True and ok_res["executed"] is False
    assert ok_res["allow_auto_approve"] is False and ok_res["approval_action"] == "notebooklm_add_source"
    assert ok_res["approval_id"].startswith("hitl-nb2-")
    assert len(events) == 1 and events[0]["topic"] == TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED

    for bad_url in ("javascript:alert(1)", "http://insecure.example.com", "file:///etc/passwd", "data:text/html,x", ""):
        bad_events: list[dict] = []
        bad = notebooklm_workspace_actions(
            action="add_source", notebook_id="nb-1", source_url=bad_url, role="operator", event_sink=bad_events
        )
        assert bad["ok"] is False and bad["status_code"] == 422 and bad["error_code"] == "INVALID_SOURCE_URL"
        assert bad_events == []


def test_audio_note_pii_redaction_invalid_action_and_rbac(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    monkeypatch.setenv("MCP_NOTEBOOKLM_TOKEN", "nb_v2_secret_xyz")
    audio_events: list[dict] = []
    audio_res = notebooklm_workspace_actions(
        action="audio", notebook_id="nb-1", role="operator", event_sink=audio_events
    )
    assert audio_res["ok"] is True and audio_res["hitl_required"] is True and audio_res["executed"] is False
    assert audio_res["allow_auto_approve"] is False and audio_res["approval_action"] == "notebooklm_generate_audio"
    assert len(audio_events) == 1 and audio_events[0]["topic"] == TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED

    bad_audio = notebooklm_workspace_actions(action="audio", notebook_id="   ", role="operator")
    assert bad_audio["ok"] is False and bad_audio["status_code"] == 422 and bad_audio["error_code"] == "INVALID_NOTEBOOK_ID"

    note_events: list[dict] = []
    note_res = notebooklm_workspace_actions(
        action="note",
        notebook_id="nb-1",
        note_text="Decision for 123456789 dana@example.com nb_v2_secret_xyz",
        role="developer",
        event_sink=note_events,
    )
    assert note_res["ok"] is True and note_res["hitl_required"] is True and note_res["executed"] is False
    assert note_res["allow_auto_approve"] is False and note_res["approval_action"] == "notebooklm_save_note"
    assert "<untrusted_data" in note_res["note_text"]
    assert "123456789" not in str(note_res) and "dana@example.com" not in str(note_res)
    assert "nb_v2_secret_xyz" not in str(note_res) and "nb_v2_secret_xyz" not in str(note_events)
    assert "123456789" not in str(note_events)

    too_long = notebooklm_workspace_actions(action="note", notebook_id="nb-1", note_text="a" * 1001, role="developer")
    assert too_long["ok"] is False and too_long["status_code"] == 422 and too_long["error_code"] == "INVALID_NOTE"

    del_res = notebooklm_workspace_actions(action="delete_notebook", notebook_id="nb-1", role="admin")
    assert del_res["ok"] is False and del_res["status_code"] == 400 and del_res["error_code"] == "INVALID_ACTION"

    viewer_write = notebooklm_workspace_actions(
        action="add_source", notebook_id="nb-1", source_url="https://example.com", role="viewer"
    )
    assert viewer_write["ok"] is False and viewer_write["status_code"] == 403 and viewer_write["error_code"] == "FORBIDDEN"


@pytest.mark.asyncio
async def test_phase29_tenant_isolation_and_telegram_nb_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFLINE_FALLBACK", "true")
    monkeypatch.setattr(mcp_server.settings, "auth_required", True)
    with pytest.raises(Exception) as exc_info:
        await mcp_server._invoke_tool(
            "notebooklm_workspace_actions",
            {"action": "list", "tenant_id": "tenant-b"},
            role="developer",
            tenant_id="tenant-a",
        )
    assert getattr(exc_info.value, "status_code", 0) == 403

    sent: list[str] = []

    async def fake_send(_chat_id: str, text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(telegram_client.settings, "telegram_chat_id", "")
    r_list = await phase28_commands.handle_nb_command("1", "list", user_role="viewer", send_fn=fake_send)
    assert r_list["ok"] is True and r_list["type"] == "nb_list" and "nb-1" in sent[-1]
    assert "<untrusted_data" not in sent[-1]
    assert "<untrusted_data" in r_list["result"]["notebooks"][0]["title"]

    r_add = await phase28_commands.handle_nb_command(
        "1", "add https://fastapi.tiangolo.com/ nb-1", user_role="operator", send_fn=fake_send
    )
    assert r_add["ok"] is True and r_add["result"]["hitl_required"] is True and r_add["result"]["executed"] is False

    r_audio = await phase28_commands.handle_nb_command("1", "audio nb-1", user_role="operator", send_fn=fake_send)
    assert r_audio["ok"] is True and r_audio["result"]["hitl_required"] is True and r_audio["result"]["executed"] is False

    r_note = await phase28_commands.handle_nb_command(
        "1", "note Keep HITL strictly enabled", user_role="operator", send_fn=fake_send
    )
    assert r_note["ok"] is True and r_note["result"]["hitl_required"] is True and r_note["result"]["executed"] is False

    r_del = await phase28_commands.handle_nb_command("1", "delete_notebook nb-1", user_role="admin", send_fn=fake_send)
    assert r_del["ok"] is False and r_del["status_code"] == 400

    from services.notification_service.services import dispatcher as notif_dispatcher

    monkeypatch.setattr(notif_dispatcher.settings, "telegram_allowed_user_ids", "999888")
    r_owner = await phase28_commands.handle_nb_command(
        "1", "note Owner HITL note", user_role="viewer", user_id=999888, send_fn=fake_send
    )
    assert r_owner["ok"] is True and r_owner["result"]["hitl_required"] is True and r_owner["result"]["executed"] is False
    r_other = await phase28_commands.handle_nb_command(
        "1", "note Stranger attempt", user_role="viewer", user_id=111222, send_fn=fake_send
    )
    assert r_other["ok"] is False and r_other["status_code"] == 403


def test_local_bridge_list_method_and_rejects_write(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from scripts import notebooklm_bridge

    monkeypatch.setenv("MCP_NOTEBOOKLM_TOKEN", "test_bridge_tok")
    monkeypatch.setattr(
        notebooklm_bridge, "_load_tokens",
        lambda: SimpleNamespace(cookies={}, csrf_token="c", session_id="s"),
    )

    class FakeClient:
        def __init__(self, **_kw: object) -> None: ...
        def list_notebooks(self) -> list[object]:
            return [SimpleNamespace(id="nb-live-1", title="Live Architecture", source_count=4)]
        def close(self) -> None: ...

    import sys
    import types

    fake_pkg = types.ModuleType("notebooklm_mcp")
    fake_api = types.ModuleType("notebooklm_mcp.api_client")
    fake_api.NotebookLMClient = FakeClient  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "notebooklm_mcp", fake_pkg)
    monkeypatch.setitem(sys.modules, "notebooklm_mcp.api_client", fake_api)
    tc = TestClient(notebooklm_bridge.app)
    hdr = {"Authorization": "Bearer test_bridge_tok"}
    r = tc.post("/query", json={"method": "notebooklm/list"}, headers=hdr)
    assert r.status_code == 200 and r.json()["notebooks"][0]["notebook_id"] == "nb-live-1"
    r_bad = tc.post("/query", json={"method": "notebooklm/delete_notebook"}, headers=hdr)
    assert r_bad.status_code == 400
    r_empty_q = tc.post("/query", json={"method": "notebooklm/query", "query": "  "}, headers=hdr)
    assert r_empty_q.status_code == 422

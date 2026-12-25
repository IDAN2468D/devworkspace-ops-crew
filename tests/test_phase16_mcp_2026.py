"""Phase 16 Track 1: Offline test suite for MCP 2026-07-28 protocol upgrade."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.mcp_server_service import protocol_2026 as mcp_2026
from services.mcp_server_service import server as mcp_server
from services.mcp_server_service import tools_dev as mcp_dev
from services.mcp_server_service.tasks_extension import TASK_REGISTRY

H26 = {"MCP-Protocol-Version": "2026-07-28"}


def _rpc(client: TestClient, method: str, params: dict[str, Any] | None = None, *, headers: dict[str, str] | None = H26, rid: int = 1):
    return client.post("/mcp", headers=headers or {}, json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})


@pytest.fixture()
def mcp_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    TASK_REGISTRY.reset()
    db_url = f"sqlite:///{tmp_path / 'mcp2026.db'}"
    engine = create_engine(db_url, future=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)"))
        conn.execute(text("INSERT INTO items (id, name) VALUES (1, 'alpha'), (2, 'beta')"))
    engine.dispose()
    monkeypatch.setattr(mcp_dev.settings, "database_url", db_url)
    monkeypatch.setattr(mcp_server.settings, "auth_required", False)
    with TestClient(mcp_server.app) as client:
        yield client
    TASK_REGISTRY.reset()


def test_stateless_2026_and_server_discover(mcp_client: TestClient) -> None:
    disc = _rpc(mcp_client, "server/discover", headers={**H26, "Mcp-Method": "server/discover"}, rid=1)
    assert disc.status_code == 200
    assert disc.headers["MCP-Protocol-Version"] == "2026-07-28"
    assert disc.headers["Mcp-Method"] == "server/discover"
    res = disc.json()["result"]
    assert res["protocolVersion"] == "2026-07-28" and res["stateless"] is True
    assert res["capabilities"]["tools"]["count"] == 73
    assert "io.modelcontextprotocol/tasks" in res["extensions"]
    assert "io.modelcontextprotocol/apps" in res["extensions"]

    call = _rpc(
        mcp_client,
        "tools/call",
        {"name": "db_readonly_query", "arguments": {"sql": "SELECT id, name FROM items ORDER BY id"}},
        headers={**H26, "Mcp-Method": "tools/call", "Mcp-Name": "db_readonly_query"},
        rid=2,
    )
    assert call.status_code == 200 and call.headers["Mcp-Name"] == "db_readonly_query"
    assert call.json()["result"]["content"]["row_count"] == 2


def test_sep2243_header_validation_rejects_mismatches(mcp_client: TestClient) -> None:
    bad_method = _rpc(mcp_client, "tools/list", headers={**H26, "Mcp-Method": "prompts/list"}, rid=3)
    assert bad_method.status_code == 400 and "Mcp-Method" in bad_method.text

    bad_name = _rpc(
        mcp_client,
        "tools/call",
        {"name": "db_readonly_query", "arguments": {"sql": "SELECT 1"}},
        headers={**H26, "Mcp-Method": "tools/call", "Mcp-Name": "other_tool"},
        rid=4,
    )
    assert bad_name.status_code == 400 and "Mcp-Name" in bad_name.text

    bad_ver = _rpc(mcp_client, "tools/list", headers={"MCP-Protocol-Version": "1999-01-01"}, rid=5)
    assert bad_ver.status_code == 400


def test_sep2549_cache_hints_on_list_endpoints(mcp_client: TestClient) -> None:
    for method, expected_scope in [
        ("tools/list", "tenant"),
        ("prompts/list", "global"),
        ("resources/list", "tenant"),
        ("resources/templates/list", "global"),
    ]:
        resp = _rpc(mcp_client, method, rid=10)
        assert resp.status_code == 200
        result = resp.json()["result"]
        assert isinstance(result["ttlMs"], int) and result["ttlMs"] > 0
        assert result["cacheScope"] == expected_scope


def test_sep2322_mrtr_missing_params_and_resume(mcp_client: TestClient) -> None:
    r1 = _rpc(mcp_client, "tools/call", {"name": "db_readonly_query", "arguments": {}}, rid=20)
    assert r1.status_code == 200
    res1 = r1.json()["result"]
    assert res1["resultType"] == "input_required" and res1["reason"] == "missing_required_parameters"
    assert res1["inputRequests"][0]["field"] == "sql"

    r2 = _rpc(
        mcp_client,
        "tools/call",
        {"name": "db_readonly_query", "arguments": {}, "inputResponses": [{"id": "param:sql", "value": "SELECT id, name FROM items WHERE id = 1"}]},
        rid=21,
    )
    assert r2.status_code == 200
    assert r2.json()["result"]["content"]["rows"][0]["name"] == "alpha"


def test_sep2322_mrtr_hitl_confirmation_flow(mcp_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list[dict[str, Any]] = []

    async def fake_enqueue(action_type: str, payload: dict[str, Any], reason: str, agent_name: str = ""):
        executed.append({"action_type": action_type, "payload": payload, "reason": reason})
        return {"action_id": "jira_99", "status": "pending"}

    monkeypatch.setattr(mcp_dev, "enqueue_hitl_action", fake_enqueue)
    base_args = {"action": "create", "issue_payload": {"project": "OPS", "summary": "Restart pod"}}

    r1 = _rpc(mcp_client, "tools/call", {"name": "jira_query_or_create", "arguments": base_args}, rid=30)
    assert r1.status_code == 200
    res1 = r1.json()["result"]
    assert res1["resultType"] == "input_required" and res1["inputRequests"][0]["id"] == "hitl_confirmation"
    assert res1["mcpApp"]["appType"] == "hitl_form" and executed == []

    r_rej = _rpc(
        mcp_client,
        "tools/call",
        {"name": "jira_query_or_create", "arguments": base_args, "inputResponses": [{"id": "hitl_confirmation", "value": {"approved": False}}]},
        rid=31,
    )
    assert r_rej.status_code == 200 and r_rej.json()["result"]["resultType"] == "rejected" and executed == []

    r_ok = _rpc(
        mcp_client,
        "tools/call",
        {"name": "jira_query_or_create", "arguments": base_args, "inputResponses": [{"id": "hitl_confirmation", "value": {"approved": True}}]},
        rid=32,
    )
    assert r_ok.status_code == 200 and r_ok.json()["result"]["content"]["action_id"] == "jira_99" and len(executed) == 1


def test_tasks_extension_lifecycle_and_subscriptions(mcp_client: TestClient) -> None:
    created = _rpc(mcp_client, "tasks/create", {"name": "sre_diagnostics", "payload": {"service": "api-gateway"}}, rid=40)
    assert created.status_code == 200
    task_id = created.json()["result"]["task"]["taskId"]
    assert created.json()["result"]["task"]["status"] == "queued"

    sub = _rpc(mcp_client, "subscriptions/listen", {"taskId": task_id, "events": ["task.updated"]}, rid=41)
    assert sub.status_code == 200
    sub_id = sub.json()["result"]["subscription"]["subscriptionId"]

    upd = _rpc(mcp_client, "tasks/update", {"taskId": task_id, "status": "completed", "progress": 100, "result": {"ok": True}}, rid=42)
    assert upd.status_code == 200 and upd.json()["result"]["task"]["status"] == "completed"

    fetched = _rpc(mcp_client, "tasks/get", {"taskId": task_id}, rid=43)
    assert fetched.status_code == 200 and fetched.json()["result"]["task"]["progress"] == 100
    assert len(TASK_REGISTRY.get_subscription(sub_id)["deliveredEvents"]) == 1

    assert _rpc(mcp_client, "tasks/get", {"taskId": "missing"}, rid=44).status_code == 404
    assert _rpc(mcp_client, "tasks/update", {"taskId": task_id, "status": "bogus"}, rid=45).status_code == 400


def test_mcp_apps_builder_and_legacy_backward_compat(mcp_client: TestClient) -> None:
    chart = mcp_2026.build_mcp_app_payload("chart", "Latency p99", {"series": [12, 18, 15]})
    blast = mcp_2026.build_mcp_app_payload("blast_radius", "Checkout Deploy", {"affected": ["api-gateway", "hitl-service"]})
    assert chart["extension"] == "io.modelcontextprotocol/apps" and chart["appType"] == "chart"
    assert blast["appType"] == "blast_radius"
    with pytest.raises(ValueError, match="Unsupported MCP App type"):
        mcp_2026.build_mcp_app_payload("invalid_widget", "Bad", {})

    legacy_init = _rpc(mcp_client, "initialize", headers={}, rid=50)
    assert legacy_init.status_code == 200 and legacy_init.json()["result"]["protocolVersion"] == "2024-11-05"

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from services.mcp_server_service import server as mcp_server
from services.mcp_server_service import tools_dev as mcp_dev
from services.mcp_server_service.tools_dev import validate_readonly_sql


@pytest.fixture()
def isolated_mcp_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "mcp_ro.db"
    db_url = f"sqlite:///{db_file}"
    engine = create_engine(db_url, future=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE demo_items (id INTEGER PRIMARY KEY, name TEXT)"))
        conn.execute(text("INSERT INTO demo_items (id, name) VALUES (1, 'alpha'), (2, 'beta')"))
    engine.dispose()

    monkeypatch.setattr(mcp_dev.settings, "database_url", db_url)
    monkeypatch.setattr(mcp_server.settings, "auth_required", False)
    with TestClient(mcp_server.app) as client:
        yield client


def test_mcp_health_tools_and_jsonrpc_list(isolated_mcp_client: TestClient):
    h = isolated_mcp_client.get("/health")
    assert h.status_code == 200
    assert h.json()["tools_count"] == 21
    assert h.json()["resources_count"] == 3

    rpc_init = isolated_mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert rpc_init.status_code == 200
    assert rpc_init.json()["result"]["serverInfo"]["name"] == "mcp-server-service"

    rpc_tools = isolated_mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert rpc_tools.status_code == 200
    names = {t["name"] for t in rpc_tools.json()["result"]["tools"]}
    assert {
        "search_workspace_hybrid",
        "enqueue_hitl_action",
        "manage_scheduled_job",
        "jira_query_or_create",
        "db_readonly_query",
        "run_targeted_tests",
    }.issubset(names)


def test_db_readonly_query_allows_select_and_blocks_writes(isolated_mcp_client: TestClient):
    assert "LIMIT 50" in validate_readonly_sql("SELECT id, name FROM demo_items")

    ok = isolated_mcp_client.post(
        "/api/v1/mcp-server/tools/db_readonly_query",
        json={"sql": "SELECT id, name FROM demo_items ORDER BY id"},
    )
    assert ok.status_code == 200
    res = ok.json()["result"]
    assert res["row_count"] == 2
    assert res["rows"][0]["name"] == "alpha"

    for bad_sql in [
        "DROP TABLE demo_items",
        "DELETE FROM demo_items",
        "SELECT * FROM demo_items; DROP TABLE demo_items",
        "UPDATE demo_items SET name='hacked'",
    ]:
        bad = isolated_mcp_client.post(
            "/api/v1/mcp-server/tools/db_readonly_query",
            json={"sql": bad_sql},
        )
        assert bad.status_code == 400


def test_jira_query_and_create_routes_to_hitl(
    isolated_mcp_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    q = isolated_mcp_client.post(
        "/api/v1/mcp-server/tools/jira_query_or_create",
        json={"action": "query", "jql": "ORDER BY updated DESC"},
    )
    assert q.status_code == 200
    assert q.json()["result"]["mode"] == "dry_run"
    assert len(q.json()["result"]["issues"]) >= 1

    captured: dict[str, Any] = {}

    async def fake_enqueue(action_type: str, payload: dict[str, Any], reason: str, agent_name: str = ""):
        captured.update({"action_type": action_type, "payload": payload, "reason": reason})
        return {"action_id": "jira_hitl_1", "status": "pending"}

    monkeypatch.setattr(mcp_dev, "enqueue_hitl_action", fake_enqueue)
    c = isolated_mcp_client.post(
        "/api/v1/mcp-server/tools/jira_query_or_create",
        json={"action": "create", "issue_payload": {"project": "OPS", "summary": "Fix K8s probe"}},
    )
    assert c.status_code == 200
    assert captured["action_type"] == "jira_create"
    assert c.json()["result"]["action_id"] == "jira_hitl_1"


def test_targeted_tests_blocks_path_traversal_and_emits_latency_metric(
    isolated_mcp_client: TestClient,
):
    bad = isolated_mcp_client.post(
        "/api/v1/mcp-server/tools/run_targeted_tests",
        json={"test_path": "../secrets/google_user_token.json"},
    )
    assert bad.status_code == 400

    metrics = isolated_mcp_client.get("/metrics").text
    assert "mcp_tool_latency_seconds" in metrics

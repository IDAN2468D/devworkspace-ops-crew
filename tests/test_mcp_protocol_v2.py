from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.mcp_server_service import resources as mcp_resources
from services.mcp_server_service import server as mcp_server
from shared.auth_utils import create_jwt_token
from shared.rbac import Role, check_mcp_resource_permission, check_mcp_tool_permission


@pytest.fixture()
def mcp_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(mcp_server.settings, "auth_required", False)
    with TestClient(mcp_server.app) as client:
        yield client


def test_rbac_resource_and_tool_permissions():
    assert check_mcp_tool_permission(Role.VIEWER, "search_workspace_hybrid") is True
    assert check_mcp_tool_permission(Role.VIEWER, "db_readonly_query") is True
    assert check_mcp_tool_permission(Role.VIEWER, "hitl_manage_action") is False
    assert check_mcp_tool_permission(Role.VIEWER, "invoke_ops_crew") is False
    assert check_mcp_tool_permission(Role.VIEWER, "index_spec_document") is False

    assert check_mcp_resource_permission(Role.VIEWER, "workspace://specs/list") is True
    assert check_mcp_resource_permission(Role.VIEWER, "workspace://specs/spec-01") is True
    assert check_mcp_resource_permission(Role.VIEWER, "workspace://hitl/pending") is True
    assert check_mcp_resource_permission(Role.VIEWER, "workspace://hitl/act_42") is True
    assert check_mcp_resource_permission(Role.VIEWER, "workspace://metrics/summary") is True
    assert check_mcp_resource_permission(Role.VIEWER, "workspace://events/topic/ops.dlq") is False
    assert check_mcp_resource_permission(Role.DEVELOPER, "workspace://events/topic/ops.dlq") is True
    assert check_mcp_resource_permission(Role.ADMIN, "workspace://events/topic/ops.dlq") is True


def test_prompts_list_get_and_rest_endpoint(mcp_client: TestClient):
    init_resp = mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert init_resp.status_code == 200
    caps = init_resp.json()["result"]["capabilities"]
    assert "prompts" in caps and "resources" in caps and "tools" in caps

    rpc_list = mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "prompts/list", "params": {}},
    )
    assert rpc_list.status_code == 200
    names = {p["name"] for p in rpc_list.json()["result"]["prompts"]}
    assert names == {"spec_compliance_review", "incident_triage", "morning_ops_brief"}

    rest_list = mcp_client.get("/api/v1/mcp-server/prompts")
    assert rest_list.status_code == 200
    assert len(rest_list.json()["prompts"]) == 3

    rpc_get = mcp_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "prompts/get",
            "params": {
                "name": "spec_compliance_review",
                "arguments": {"repo": "IDAN2468D/devworkspace-ops-crew", "pr_number": "42"},
            },
        },
    )
    assert rpc_get.status_code == 200
    res = rpc_get.json()["result"]
    assert "messages" in res
    assert "PR #42" in res["messages"][0]["content"]["text"]
    assert "IDAN2468D/devworkspace-ops-crew" in res["messages"][0]["content"]["text"]

    missing_args = mcp_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "prompts/get",
            "params": {"name": "spec_compliance_review", "arguments": {"repo": "only-repo"}},
        },
    )
    assert missing_args.status_code == 400

    unknown_prompt = mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 5, "method": "prompts/get", "params": {"name": "no_such_prompt"}},
    )
    assert unknown_prompt.status_code == 404

    metrics_text = mcp_client.get("/metrics").text
    assert "mcp_prompt_requests_total" in metrics_text


def test_dynamic_resource_templates_read_and_rbac(
    mcp_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    tpl_resp = mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 10, "method": "resources/templates/list", "params": {}},
    )
    assert tpl_resp.status_code == 200
    templates = {t["uriTemplate"] for t in tpl_resp.json()["result"]["resourceTemplates"]}
    assert templates == {
        "workspace://specs/{doc_id}",
        "workspace://hitl/{action_id}",
        "workspace://events/topic/{topic}",
    }

    async def fake_spec(doc_id: str, tenant_id: str = "default") -> dict[str, Any]:
        return {"uri": f"workspace://specs/{doc_id}", "doc_id": doc_id, "tenant_id": tenant_id, "data": {"title": "SPEC"}}

    async def fake_hitl(action_id: str, tenant_id: str = "default") -> dict[str, Any]:
        return {"uri": f"workspace://hitl/{action_id}", "action_id": action_id, "tenant_id": tenant_id, "data": {"status": "pending"}}

    async def fake_events(topic: str, tenant_id: str = "default") -> dict[str, Any]:
        return {"uri": f"workspace://events/topic/{topic}", "topic": topic, "tenant_id": tenant_id, "data": {"hits": [{"id": "e1"}]}}

    monkeypatch.setitem(mcp_resources.RESOURCE_TEMPLATES[0], "fn", fake_spec)
    monkeypatch.setitem(mcp_resources.RESOURCE_TEMPLATES[1], "fn", fake_hitl)
    monkeypatch.setitem(mcp_resources.RESOURCE_TEMPLATES[2], "fn", fake_events)

    spec_read = mcp_client.post(
        "/mcp",
        headers={"X-Tenant-ID": "acme", "X-User-Role": "viewer"},
        json={"jsonrpc": "2.0", "id": 11, "method": "resources/read", "params": {"uri": "workspace://specs/spec-42"}},
    )
    assert spec_read.status_code == 200
    assert spec_read.json()["result"]["doc_id"] == "spec-42"
    assert spec_read.json()["result"]["tenant_id"] == "acme"

    hitl_read = mcp_client.post(
        "/mcp",
        headers={"X-User-Role": "viewer"},
        json={"jsonrpc": "2.0", "id": 12, "method": "resources/read", "params": {"uri": "workspace://hitl/act-99"}},
    )
    assert hitl_read.status_code == 200
    assert hitl_read.json()["result"]["action_id"] == "act-99"

    viewer_events = mcp_client.post(
        "/mcp",
        headers={"X-User-Role": "viewer"},
        json={"jsonrpc": "2.0", "id": 13, "method": "resources/read", "params": {"uri": "workspace://events/topic/ops.dlq"}},
    )
    assert viewer_events.status_code == 403

    dev_events = mcp_client.post(
        "/mcp",
        headers={"X-User-Role": "developer"},
        json={"jsonrpc": "2.0", "id": 14, "method": "resources/read", "params": {"uri": "workspace://events/topic/ops.dlq"}},
    )
    assert dev_events.status_code == 200
    assert dev_events.json()["result"]["topic"] == "ops.dlq"

    unknown_uri = mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 15, "method": "resources/read", "params": {"uri": "workspace://unknown/xyz"}},
    )
    assert unknown_uri.status_code == 404

    metrics_text = mcp_client.get("/metrics").text
    assert "mcp_resource_reads_total" in metrics_text


def test_jwt_auth_and_caller_metric_label(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(mcp_server.settings, "auth_required", True)
    viewer_jwt = create_jwt_token(
        "u-viewer",
        mcp_server.settings.jwt_secret_key,
        algorithm=mcp_server.settings.jwt_algorithm,
        role="viewer",
        tenant_id="t1",
    )
    dev_jwt = create_jwt_token(
        "u-dev",
        mcp_server.settings.jwt_secret_key,
        algorithm=mcp_server.settings.jwt_algorithm,
        role="developer",
        tenant_id="t1",
    )

    with TestClient(mcp_server.app) as client:
        unauth = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 20, "method": "prompts/list", "params": {}},
        )
        assert unauth.status_code == 401

        viewer_forbidden = client.post(
            "/mcp",
            headers={"Authorization": f"Bearer {viewer_jwt}"},
            json={"jsonrpc": "2.0", "id": 21, "method": "resources/read", "params": {"uri": "workspace://events/topic/ops.dlq"}},
        )
        assert viewer_forbidden.status_code == 403

        ok = client.post(
            "/mcp",
            headers={"Authorization": f"Bearer {dev_jwt}", "X-MCP-Caller": "ops-agent"},
            json={
                "jsonrpc": "2.0",
                "id": 22,
                "method": "tools/call",
                "params": {"name": "jira_query_or_create", "arguments": {"action": "query"}},
            },
        )
        assert ok.status_code == 200
        metrics_text = client.get("/metrics").text
        assert 'caller="ops-agent"' in metrics_text

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import jwt
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.auth_service import main as auth_main
from services.mcp_server_service import server as mcp_server
from services.ops_agent_service.mcp_client import UnifiedMCPClient
from services.scheduler_service import db as scheduler_db
from services.scheduler_service import main as scheduler_main
from shared.auth_utils import create_jwt_token, decode_jwt_token
from shared.events import ALL_TOPICS, TOPIC_RAG_DOCUMENTS_UPDATED, KafkaEventBus
from shared.rbac import Role, check_mcp_tool_permission, check_permission
from shared.schemas import DomainEvent
from shared.tracing import (
    TRACEPARENT_HEADER,
    extract_traceparent,
    generate_traceparent,
    get_current_traceparent,
    init_tracing,
    inject_kafka_trace_headers,
    inject_trace_headers,
    parse_traceparent,
    traceparent_ctx,
)


def test_init_tracing_noop_fallback_and_traceparent_propagation():
    app = FastAPI()
    handle1 = init_tracing(app, "test-service", otlp_endpoint="")
    handle2 = init_tracing(app, "test-service", otlp_endpoint="")
    assert handle1.mode == "noop"
    assert handle1.enabled is False
    assert handle2.service_name == "test-service"

    @app.get("/ping")
    def ping():
        return {
            "traceparent": get_current_traceparent(),
            "outbound": inject_trace_headers({"X-Test": "1"}),
            "kafka": dict(inject_kafka_trace_headers([])),
        }

    with TestClient(app) as client:
        r1 = client.get("/ping")
        assert r1.status_code == 200
        tp1 = r1.headers[TRACEPARENT_HEADER]
        parsed1 = parse_traceparent(tp1)
        assert parsed1 is not None
        assert r1.json()["traceparent"] == tp1
        assert r1.json()["outbound"][TRACEPARENT_HEADER] == tp1
        assert TRACEPARENT_HEADER in r1.json()["kafka"]

        incoming = generate_traceparent()
        incoming_tid = parse_traceparent(incoming)["trace_id"]
        r2 = client.get("/ping", headers={TRACEPARENT_HEADER: incoming})
        assert r2.status_code == 200
        propagated = parse_traceparent(r2.headers[TRACEPARENT_HEADER])
        assert propagated is not None
        assert propagated["trace_id"] == incoming_tid


def test_jwt_role_and_tenant_backward_compatibility():
    secret = "test-jwt-secret-key-at-least-32-bytes"
    token = create_jwt_token("u-1", secret, role="admin", tenant_id="acme")
    claims = decode_jwt_token(token, secret)
    assert claims["sub"] == "u-1"
    assert claims["role"] == "admin"
    assert claims["tenant_id"] == "acme"

    # Legacy token lacking role and tenant_id must still decode with safe defaults
    legacy_token = jwt.encode({"sub": "legacy-user", "email": "old@example.com"}, secret, algorithm="HS256")
    legacy_claims = decode_jwt_token(legacy_token, secret)
    assert legacy_claims["sub"] == "legacy-user"
    assert legacy_claims["role"] == "developer"
    assert legacy_claims["tenant_id"] == "default"

    # auth_service._create_jwt emits role and tenant_id
    fake_user = SimpleNamespace(user_id="u-auth", google_sub="gsub-1", email="dev@example.com")
    issued = auth_main._create_jwt(fake_user, role="viewer", tenant_id="tenant-x")
    decoded_issued = decode_jwt_token(
        issued, auth_main.settings.jwt_secret_key, auth_main.settings.jwt_algorithm
    )
    assert decoded_issued["role"] == "viewer"
    assert decoded_issued["tenant_id"] == "tenant-x"


def test_rbac_permission_matrix():
    # Viewer blocked from /ops/run & /hitl/approve & mutating ops, allowed read-only
    assert check_permission(Role.VIEWER, "POST", "/api/v1/ops/run") is False
    assert check_permission(Role.VIEWER, "POST", "/api/v1/hitl/approve") is False
    assert check_permission(Role.VIEWER, "POST", "/api/v1/hitl/actions/act-1/approve") is False
    assert check_permission(Role.VIEWER, "DELETE", "/api/v1/scheduler/jobs/j1") is False
    assert check_permission(Role.VIEWER, "GET", "/api/v1/scheduler/jobs") is True
    assert check_permission(Role.VIEWER, "POST", "/api/v1/rag/query") is True

    # Developer allowed /ops/run and workspace endpoints, blocked from admin-only endpoints
    assert check_permission(Role.DEVELOPER, "POST", "/api/v1/ops/run") is True
    assert check_permission(Role.DEVELOPER, "POST", "/api/v1/scheduler/jobs") is True
    assert check_permission(Role.DEVELOPER, "POST", "/api/v1/admin/tenants") is False

    # Admin has full access
    assert check_permission(Role.ADMIN, "POST", "/api/v1/ops/run") is True
    assert check_permission(Role.ADMIN, "POST", "/api/v1/hitl/approve") is True
    assert check_permission(Role.ADMIN, "POST", "/api/v1/admin/tenants") is True

    # MCP tool permissions
    assert check_mcp_tool_permission(Role.VIEWER, "search_workspace_hybrid") is True
    assert check_mcp_tool_permission(Role.VIEWER, "enqueue_hitl_action") is False
    assert check_mcp_tool_permission(Role.DEVELOPER, "enqueue_hitl_action") is True
    assert check_mcp_tool_permission(Role.ADMIN, "manage_scheduled_job") is True


def test_mcp_server_rbac_enforcement(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(mcp_server.settings, "auth_required", True)
    secret = mcp_server.settings.jwt_secret_key
    algo = mcp_server.settings.jwt_algorithm

    viewer_token = create_jwt_token("v1", secret, algorithm=algo, role="viewer", tenant_id="t1")
    dev_token = create_jwt_token("d1", secret, algorithm=algo, role="developer", tenant_id="t1")

    async def fake_enqueue(**kwargs):
        return {"action_id": "act-99", "status": "pending"}

    monkeypatch.setitem(mcp_server.TOOL_REGISTRY["enqueue_hitl_action"], "fn", fake_enqueue)

    with TestClient(mcp_server.app) as client:
        # Missing token -> 401
        r_unauth = client.get("/api/v1/mcp-server/tools")
        assert r_unauth.status_code == 401

        # Viewer can list tools, but is blocked (403) from write tool enqueue_hitl_action
        r_list = client.get("/api/v1/mcp-server/tools", headers={"Authorization": f"Bearer {viewer_token}"})
        assert r_list.status_code == 200

        r_forbidden = client.post(
            "/api/v1/mcp-server/tools/enqueue_hitl_action",
            headers={"Authorization": f"Bearer {viewer_token}"},
            json={"action_type": "gmail_send", "payload": {}, "reason": "test"},
        )
        assert r_forbidden.status_code == 403

        # Developer is allowed to invoke enqueue_hitl_action
        r_allowed = client.post(
            "/api/v1/mcp-server/tools/enqueue_hitl_action",
            headers={"Authorization": f"Bearer {dev_token}"},
            json={"action_type": "gmail_send", "payload": {}, "reason": "test"},
        )
        assert r_allowed.status_code == 200
        assert r_allowed.json()["result"]["action_id"] == "act-99"


def test_scheduler_tenant_isolation(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'scheduler_tenant_test.db').as_posix()}"
    original_url = scheduler_db.settings.database_url
    scheduler_db.configure_database(db_url)
    try:
        with TestClient(scheduler_main.app) as client:
            r_a = client.post(
                "/api/v1/scheduler/jobs",
                headers={"X-Tenant-ID": "tenant-alpha"},
                json={"job_id": "job_alpha", "name": "Alpha Job", "job_type": "ops_run", "interval_minutes": 60},
            )
            assert r_a.status_code == 200
            assert r_a.json()["tenant_id"] == "tenant-alpha"

            r_b = client.post(
                "/api/v1/scheduler/jobs",
                headers={"X-Tenant-ID": "tenant-beta"},
                json={"job_id": "job_beta", "name": "Beta Job", "job_type": "ops_run", "interval_minutes": 60},
            )
            assert r_b.status_code == 200
            assert r_b.json()["tenant_id"] == "tenant-beta"

            # Each tenant sees only its own jobs
            alpha_ids = {j["job_id"] for j in client.get("/api/v1/scheduler/jobs", headers={"X-Tenant-ID": "tenant-alpha"}).json()}
            beta_ids = {j["job_id"] for j in client.get("/api/v1/scheduler/jobs", headers={"X-Tenant-ID": "tenant-beta"}).json()}
            assert alpha_ids == {"job_alpha"}
            assert beta_ids == {"job_beta"}

            # Cross-tenant delete and runs access are blocked with 404
            assert client.delete("/api/v1/scheduler/jobs/job_beta", headers={"X-Tenant-ID": "tenant-alpha"}).status_code == 404
            assert client.get("/api/v1/scheduler/jobs/job_beta/runs", headers={"X-Tenant-ID": "tenant-alpha"}).status_code == 404
    finally:
        scheduler_db.configure_database(original_url)


def test_kafka_traceparent_injection_and_extraction():
    assert TOPIC_RAG_DOCUMENTS_UPDATED == "rag.documents.updated"
    assert TOPIC_RAG_DOCUMENTS_UPDATED in ALL_TOPICS

    bus = KafkaEventBus(service_name="rag-service", enabled=False)
    observed: list[str] = []

    async def subscriber(topic: str, event: DomainEvent) -> None:
        observed.append(get_current_traceparent())

    bus.subscribe_local([TOPIC_RAG_DOCUMENTS_UPDATED], subscriber)

    tp = generate_traceparent()
    token = traceparent_ctx.set(tp)
    try:
        asyncio.run(
            bus.publish(
                TOPIC_RAG_DOCUMENTS_UPDATED,
                "DOCUMENT_UPDATED",
                {"doc_id": "SPEC.md", "new_hash": "abc123"},
            )
        )
    finally:
        traceparent_ctx.reset(token)

    assert len(bus.published_headers) == 1
    pub_topic, pub_headers = bus.published_headers[0]
    assert pub_topic == TOPIC_RAG_DOCUMENTS_UPDATED
    assert extract_traceparent(pub_headers) == tp
    assert observed == [tp]

    # Verify _consume_loop extracts traceparent from Kafka message headers
    consumed_tp: list[str] = []
    incoming_tp = generate_traceparent()
    sample_event = DomainEvent(
        event_type="DOCUMENT_UPDATED",
        source_service="rag-service",
        payload={"doc_id": "PLAN.md"},
    )

    class FakeConsumer:
        def __aiter__(self):
            self._items = [
                SimpleNamespace(
                    topic=TOPIC_RAG_DOCUMENTS_UPDATED,
                    value=sample_event.model_dump(mode="json"),
                    headers=[(TRACEPARENT_HEADER, incoming_tp.encode("utf-8"))],
                )
            ]
            return self

        async def __anext__(self):
            if not self._items:
                raise StopAsyncIteration
            return self._items.pop(0)

    async def consumer_handler(topic: str, event: DomainEvent) -> None:
        consumed_tp.append(get_current_traceparent())

    bus._consumer = FakeConsumer()
    asyncio.run(bus._consume_loop(consumer_handler))
    assert consumed_tp == [incoming_tp]


def test_mcp_client_propagates_traceparent_in_headers_and_jsonrpc_meta():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"content": "ok"}})

    client = UnifiedMCPClient(base_url="http://mcp-test:8007", transport=httpx.MockTransport(handler))
    tp = generate_traceparent()
    token = traceparent_ctx.set(tp)
    try:
        res = asyncio.run(client.call_tool("search_workspace_hybrid", {"query": "SPEC"}))
    finally:
        traceparent_ctx.reset(token)

    assert res == "ok"
    assert captured["headers"].get(TRACEPARENT_HEADER) == tp
    assert captured["body"]["meta"][TRACEPARENT_HEADER] == tp


def test_grafana_dashboard_and_prometheus_alerts_ai_observability():
    repo_root = Path(__file__).resolve().parents[1]
    dash_path = repo_root / "infra" / "grafana" / "provisioning" / "dashboards" / "ops_crew_overview.json"
    alerts_path = repo_root / "infra" / "prometheus" / "alert_rules.yml"

    dashboard = json.loads(dash_path.read_text(encoding="utf-8"))
    exprs = [t["expr"] for p in dashboard["panels"] for t in p.get("targets", [])]
    joined_exprs = "\n".join(exprs)
    assert "llm_ttft_seconds_bucket" in joined_exprs
    assert "semantic_cache_hits_total" in joined_exprs
    assert "llm_cost_usd_total" in joined_exprs
    assert "kafka_dlq_queue_size" in joined_exprs
    assert "hitl_decisions_total" in joined_exprs

    alert_cfg = yaml.safe_load(alerts_path.read_text(encoding="utf-8"))
    rules = [r for g in alert_cfg["groups"] for r in g["rules"]]
    alert_names = {r["alert"] for r in rules}
    assert {
        "HighTTFTP95",
        "LowSemanticCacheHitRatio",
        "HighTokenCostByModel",
        "HighDLQQueueSize",
        "HighHITLRejectionRate",
    }.issubset(alert_names)

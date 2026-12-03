"""Phase 7 Step 7.1 test suite: SRE Agent, Learned Memory, Output Budget, MCP SRE, Webhooks & Operator Sweep."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from services.api_gateway import main as gateway_main
from services.api_gateway.webhooks import verify_alertmanager_secret
from services.mcp_server_service.tools_sre import (
    check_service_graph,
    query_prometheus_instant,
    query_tempo_traces,
    reset_mock_sre_store,
    set_mock_sre_data,
)
from services.ops_agent_service import main as ops_main
from services.ops_agent_service.agents import build_ops_supervisor, select_team_mode
from services.ops_agent_service.agents_sre import IncidentSREAgent
from services.ops_agent_service.learned_memory import LearnedMemoryStore
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.output_budget import apply_output_budget, budget_tool_output
from services.scheduler_service.operator_jobs import (
    OPERATOR_SWEEP_JOB_ID,
    build_operator_jobs,
    register_operator_jobs,
    run_operator_sweep,
)
from shared.events import (
    ALL_TOPICS,
    TOPIC_A2A_TASK_UPDATED,
    TOPIC_FINOPS_ANOMALY_DETECTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SECURITY_CVE_VERIFIED,
    TOPIC_SPEC_DRIFT_DETECTED,
    TOPIC_SRE_INCIDENT_DIAGNOSED,
    KafkaEventBus,
)
from shared.schemas_phase7 import (
    A2ATaskState,
    AlertmanagerWebhookPayload,
    BiTemporalEdge,
    FinOpsAnomalyReport,
    IncidentDiagnosis,
    LearnedInsight,
    SecurityFindingVerdict,
)


def _sign_hmac(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.fixture(autouse=True)
def _reset_sre_mocks():
    reset_mock_sre_store()
    yield
    reset_mock_sre_store()


@pytest.fixture()
def gateway_client(monkeypatch: pytest.MonkeyPatch):
    gateway_main.event_bus.published_events.clear()
    gateway_main.event_bus._local_subscribers.clear()
    monkeypatch.setattr(gateway_main.settings, "alertmanager_webhook_secret", "")
    monkeypatch.setattr(gateway_main.settings, "webhook_auto_triage", False)
    monkeypatch.setattr(gateway_main.settings, "auth_required", False)
    with TestClient(gateway_main.app) as client:
        yield client


# ---------------------------------------------------------------------------
# 1. Shared Phase 7 Schemas & Kafka Topics
# ---------------------------------------------------------------------------


def test_phase7_schemas_validation_and_bounds():
    diag = IncidentDiagnosis(
        incident_id="inc_001",
        service_name="ops-agent-service",
        severity="HIGH",
        root_cause_summary="5xx spike after deploy",
        correlated_trace_ids=["trace-1"],
        suspect_commits=["abc123"],
        recommended_action="rollback",
        confidence=0.85,
    )
    assert diag.confidence == 0.85

    with pytest.raises(ValidationError):
        IncidentDiagnosis(
            incident_id="inc_bad",
            service_name="ops-agent-service",
            severity="HIGH",
            root_cause_summary="bad confidence",
            recommended_action="observe",
            confidence=1.5,
        )

    verdict = SecurityFindingVerdict(
        cve_id="CVE-2026-0001",
        package_name="urllib3",
        affected_services=["api-gateway"],
        reachability_tier="internet_unauth",
        falsifier_status="confirmed",
        evidence="Exposed via ingress",
        root_cause_file="requirements.txt",
    )
    assert verdict.falsifier_status == "confirmed"

    finops = FinOpsAnomalyReport(
        tenant_id="tenant-a",
        total_cost_usd=18.5,
        baseline_cost_usd=10.0,
        cache_hit_rate=0.42,
        top_offending_agent="OpsSupervisor",
    )
    assert finops.window_hours == 24

    insight = LearnedInsight(
        title="Check Redis pool on OOM",
        domain="sre",
        actionable_rule="Verify maxclients before restarting worker pods.",
        source_run_id="run_123",
    )
    assert insight.learning_id.startswith("lrn_")
    assert insight.approved_by is None

    task = A2ATaskState(tenant_id="tenant-a", status="input-required", hitl_action_id="act-1")
    assert task.task_id.startswith("task_")

    edge = BiTemporalEdge(
        source_entity="service:api-gateway",
        relation="depends_on",
        target_entity="service:ops-agent-service",
    )
    assert edge.valid_to is None


def test_phase7_kafka_topics_registered_without_breaking_existing():
    phase7_topics = {
        TOPIC_SRE_INCIDENT_DIAGNOSED,
        TOPIC_SECURITY_CVE_VERIFIED,
        TOPIC_FINOPS_ANOMALY_DETECTED,
        TOPIC_SPEC_DRIFT_DETECTED,
        TOPIC_A2A_TASK_UPDATED,
    }
    assert phase7_topics.issubset(set(ALL_TOPICS))
    assert TOPIC_OPS_RUN_COMPLETED in ALL_TOPICS


# ---------------------------------------------------------------------------
# 2. Tool Output Budgeting (`output_budget.py`)
# ---------------------------------------------------------------------------


def test_output_budget_passthrough_under_limit():
    short_text = "INFO: all systems nominal\n" * 5
    assert apply_output_budget(short_text, max_chars=4000) == short_text


def test_output_budget_truncates_and_preserves_head_tail_and_error_warn():
    lines = [f"INFO line {i:03d}: routine processing payload data" for i in range(1, 201)]
    lines[75] = "ERROR line 076: database connection pool exhausted"
    lines[120] = "WARN line 121: retry queue depth exceeded threshold"
    big_log = "\n".join(lines)
    assert len(big_log) > 4000

    budgeted = apply_output_budget(big_log, max_chars=4000, head_lines=20, tail_lines=20)
    assert len(budgeted) <= 4000
    assert "[OUTPUT_BUDGET_APPLIED:" in budgeted
    assert "filtered_lines=" in budgeted
    assert "priority_error_warn_lines=2" in budgeted
    # Head 20 preserved
    assert "INFO line 001:" in budgeted
    assert "INFO line 020:" in budgeted
    # ERROR & WARN in the middle preserved
    assert "ERROR line 076: database connection pool exhausted" in budgeted
    assert "WARN line 121: retry queue depth exceeded threshold" in budgeted
    # Tail 20 preserved
    assert "INFO line 181:" in budgeted
    assert "INFO line 200:" in budgeted
    # Middle INFO omitted
    assert "INFO line 050:" not in budgeted


@pytest.mark.asyncio
async def test_budget_tool_output_decorator_sync_and_async():
    @budget_tool_output(max_chars=500, head_lines=3, tail_lines=3)
    def sync_tool() -> str:
        return "\n".join(
            [f"INFO {i} " + ("x" * 30) for i in range(40)]
            + ["ERROR critical failure"]
            + [f"INFO tail {i}" for i in range(5)]
        )

    @budget_tool_output(max_chars=500, head_lines=3, tail_lines=3)
    async def async_tool() -> dict[str, Any]:
        return {"items": [{"idx": i, "msg": "payload-" + ("y" * 40)} for i in range(40)]}

    sync_out = sync_tool()
    assert isinstance(sync_out, str)
    assert len(sync_out) <= 500
    assert "[OUTPUT_BUDGET_APPLIED:" in sync_out

    async_out = await async_tool()
    assert isinstance(async_out, str)
    assert len(async_out) <= 500
    assert "[OUTPUT_BUDGET_APPLIED:" in async_out


# ---------------------------------------------------------------------------
# 3. Learned Memory (`learned_memory.py`) & Endpoint
# ---------------------------------------------------------------------------


def test_learned_memory_hitl_gate_and_tenant_domain_isolation(monkeypatch: pytest.MonkeyPatch):
    captured_posts: list[dict[str, Any]] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"action_id": "hitl_act_999"}

    def _fake_post(url: str, json: dict[str, Any], timeout: float):
        captured_posts.append({"url": url, "json": json, "timeout": timeout})
        return _FakeResp()

    monkeypatch.setattr("services.ops_agent_service.learned_memory.httpx.post", _fake_post)

    store = LearnedMemoryStore(use_chroma=False, hitl_service_url="http://hitl-service:8002")
    proposal = store.propose_learning(
        title="Kafka consumer lag spike fix",
        domain="sre",
        actionable_rule="Check ops.dlq before scaling consumers.",
        source_run_id="run_42",
        tenant_id="tenant-alpha",
    )
    assert proposal["status"] == "pending_hitl"
    assert proposal["action_type"] == "save_learning"
    assert proposal["risk_level"] == "MEDIUM"
    assert proposal["action_id"] == "hitl_act_999"
    assert len(captured_posts) == 1
    assert captured_posts[0]["url"].endswith("/api/v1/hitl/enqueue")

    # Must NOT be stored or retrievable before HITL approval
    assert store.search_learnings("Kafka consumer lag", domain="sre", tenant_id="tenant-alpha") == []
    assert store.list_learnings(tenant_id="tenant-alpha") == []

    # Empty approver rejected
    with pytest.raises(ValueError, match="approved_by"):
        store.commit_approved_learning(proposal["insight"], approved_by="   ")

    # Commit after HITL approval
    committed = store.commit_approved_learning(
        proposal["insight"],
        approved_by="idan-admin",
        action_id="hitl_act_999",
    )
    assert committed.approved_by == "idan-admin"

    # Retrievable by matching tenant & domain
    hits = store.search_learnings("Kafka lag", domain="sre", tenant_id="tenant-alpha", top_k=3)
    assert len(hits) == 1
    assert hits[0].title == "Kafka consumer lag spike fix"

    # Isolated from other tenants and domains
    assert store.search_learnings("Kafka lag", domain="sre", tenant_id="tenant-beta") == []
    assert store.search_learnings("Kafka lag", domain="finops", tenant_id="tenant-alpha") == []


def test_ops_learnings_http_endpoint(monkeypatch: pytest.MonkeyPatch):
    local_store = LearnedMemoryStore(use_chroma=False)
    local_store.commit_approved_learning(
        {
            "title": "Tempo slow trace triage",
            "domain": "sre",
            "actionable_rule": "Inspect DB spans > 500ms first.",
            "source_run_id": "run_7",
            "tenant_id": "tenant-http",
        },
        approved_by="reviewer",
    )
    monkeypatch.setattr(ops_main, "learned_memory_store", local_store)

    client = TestClient(ops_main.app)
    resp = client.get(
        "/api/v1/ops/learnings",
        params={"domain": "sre", "q": "Tempo"},
        headers={"X-Tenant-ID": "tenant-http"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tenant_id"] == "tenant-http"
    assert len(body["learnings"]) == 1
    assert body["learnings"][0]["title"] == "Tempo slow trace triage"


# ---------------------------------------------------------------------------
# 4. MCP SRE Tools (`services/mcp_server_service/tools_sre.py`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_tools_sre_in_memory_fallbacks():
    prom = await query_prometheus_instant("up", use_mock=True)
    assert prom["status"] == "success"
    assert prom["mode"] == "mock"
    assert len(prom["data"]["result"]) >= 1

    with pytest.raises(ValueError, match="promql"):
        await query_prometheus_instant("   ", use_mock=True)

    traces = await query_tempo_traces("ops-agent-service", limit=5, min_duration_ms=500, use_mock=True)
    assert traces["status"] == "success"
    assert traces["mode"] == "mock"
    assert traces["count"] == 1
    assert traces["traces"][0]["status"] == "ERROR"

    with pytest.raises(ValueError, match="service_name"):
        await query_tempo_traces("", use_mock=True)

    healthy_graph = await check_service_graph("ops-agent-service", use_mock=True)
    assert healthy_graph["health_status"] == "healthy"
    assert "ops-agent-service" in healthy_graph["nodes"]

    set_mock_sre_data(
        graph_edges=[
            {"source": "api-gateway", "target": "ops-agent-service", "rps": 20.0, "error_rate": 0.18, "p95_ms": 1450.0}
        ]
    )
    degraded_graph = await check_service_graph("ops-agent-service", use_mock=True)
    assert degraded_graph["health_status"] == "degraded"
    assert len(degraded_graph["unhealthy_edges"]) == 1


# ---------------------------------------------------------------------------
# 5. IncidentSREAgent & Dynamic Agno Team Modes (`route` / `tasks`)
# ---------------------------------------------------------------------------


def test_incident_sre_agent_investigation_uses_learned_memory_and_hitl(monkeypatch: pytest.MonkeyPatch):
    hitl_calls: list[dict[str, Any]] = []

    def _fake_rollback(service_name: str, target_revision: str, reason: str) -> str:
        hitl_calls.append({"service": service_name, "revision": target_revision, "reason": reason})
        return "Queued sre_deployment_rollback in test."

    monkeypatch.setattr("services.ops_agent_service.agents_sre.request_sre_rollback", _fake_rollback)
    monkeypatch.setattr(
        "services.ops_agent_service.agents_sre.fetch_prometheus_snapshot",
        lambda svc, query="up": json.dumps({"service": svc, "error_rate_5xx": 0.21}),
    )
    monkeypatch.setattr(
        "services.ops_agent_service.agents_sre.fetch_tempo_traces",
        lambda svc, limit=5: json.dumps({"traces": [{"trace_id": "tr_abc_999", "status": "ERROR"}]}),
    )

    mem = LearnedMemoryStore(use_chroma=False)
    mem.commit_approved_learning(
        {
            "title": "ops-agent-service High5xxErrorRate runbook",
            "domain": "sre",
            "actionable_rule": "Rollback immediately when 5xx > 10%.",
            "source_run_id": "run_prev",
            "tenant_id": "tenant-sre",
        },
        approved_by="sre-lead",
    )

    agent = IncidentSREAgent(memory_store=mem)
    alert_payload = AlertmanagerWebhookPayload(
        status="firing",
        alerts=[
            {
                "labels": {
                    "service": "ops-agent-service",
                    "alertname": "High5xxErrorRate",
                    "severity": "CRITICAL",
                },
                "annotations": {"summary": "5xx error rate above 20%"},
            }
        ],
    )
    diagnosis = agent.investigate(alert_payload, tenant_id="tenant-sre", queue_hitl=True)
    assert isinstance(diagnosis, IncidentDiagnosis)
    assert diagnosis.service_name == "ops-agent-service"
    assert diagnosis.severity == "CRITICAL"
    assert diagnosis.recommended_action == "rollback"
    assert diagnosis.correlated_trace_ids == ["tr_abc_999"]
    assert diagnosis.confidence == 0.88
    assert "Matched learned rule" in diagnosis.root_cause_summary
    assert len(hitl_calls) == 1
    assert hitl_calls[0]["service"] == "ops-agent-service"


def test_dynamic_team_modes_route_and_tasks_register_sre_agent():
    assert select_team_mode("בדוק התראת Prometheus ב-ops-agent-service") == "route"
    assert select_team_mode("הרץ release gate מלא לפני הפצה") == "tasks"
    assert select_team_mode("הכן בריף בוקר") == "tasks"

    bundle = MCPToolBundle()
    default_team = build_ops_supervisor(bundle)
    assert len(default_team.members) == 5

    route_team = build_ops_supervisor(bundle, mode="route")
    assert route_team.mode == "route"
    assert any(m.name == "IncidentSREAgent" for m in route_team.members)

    tasks_team = build_ops_supervisor(bundle, mode="tasks")
    assert tasks_team.mode == "tasks"
    assert any(m.name == "IncidentSREAgent" for m in tasks_team.members)


# ---------------------------------------------------------------------------
# 6. Alertmanager Webhook (`api_gateway`) & 15m Operator Sweep (`scheduler_service`)
# ---------------------------------------------------------------------------


def test_alertmanager_webhook_auth_and_event_publish(
    gateway_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    secret = "am-secret-xyz"
    monkeypatch.setattr(gateway_main.settings, "alertmanager_webhook_secret", secret)

    payload_dict = {
        "status": "firing",
        "receiver": "ops-crew-sre",
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "HighLatencyP95",
                    "service": "ops-agent-service",
                    "severity": "critical",
                },
                "annotations": {"summary": "p95 latency > 2s"},
            }
        ],
    }
    raw_body = json.dumps(payload_dict).encode("utf-8")

    # Helper verification
    valid_sig = _sign_hmac(raw_body, secret)
    assert verify_alertmanager_secret(raw_body, valid_sig, None, None, secret) is True
    assert verify_alertmanager_secret(raw_body, None, secret, None, secret) is True
    assert verify_alertmanager_secret(raw_body, None, None, f"Bearer {secret}", secret) is True
    assert verify_alertmanager_secret(raw_body, "sha256=bad", None, None, secret) is False

    # Missing secret -> 401
    resp_unauth = gateway_client.post(
        "/api/v1/webhooks/alertmanager",
        content=raw_body,
        headers={"Content-Type": "application/json"},
    )
    assert resp_unauth.status_code == 401
    assert len(gateway_main.event_bus.published_events) == 0

    # Valid HMAC signature -> 200 + publishes TOPIC_SRE_INCIDENT_DIAGNOSED
    resp_ok = gateway_client.post(
        "/api/v1/webhooks/alertmanager",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Alertmanager-Signature": valid_sig,
        },
    )
    assert resp_ok.status_code == 200
    data = resp_ok.json()
    assert data["status"] == "accepted"
    assert data["alerts_received"] == 1
    assert data["services"] == ["ops-agent-service"]
    assert data["severity"] == "CRITICAL"

    assert len(gateway_main.event_bus.published_events) == 1
    topic, event = gateway_main.event_bus.published_events[0]
    assert topic == TOPIC_SRE_INCIDENT_DIAGNOSED
    assert event.payload["trigger_source"] == "alertmanager"


@pytest.mark.asyncio
async def test_operator_sweep_15m_registration_and_execution():
    jobs = build_operator_jobs()
    assert OPERATOR_SWEEP_JOB_ID in jobs
    sweep_job = jobs[OPERATOR_SWEEP_JOB_ID]
    assert sweep_job.interval_minutes == 15
    assert sweep_job.cron_expression == "*/15 * * * *"
    assert sweep_job.job_type == "operator_sweep"

    local_store: dict[str, Any] = {}
    assert OPERATOR_SWEEP_JOB_ID in register_operator_jobs(local_store)
    assert register_operator_jobs(local_store) == []  # Idempotent

    bus = KafkaEventBus(service_name="scheduler-test", enabled=False)

    # Healthy sweep -> no anomalies, no event
    healthy = await run_operator_sweep(
        client=None,
        payload={"use_mock": True, "mock_dlq_count": 0},
        event_bus=bus,
    )
    assert healthy["status"] == "healthy"
    assert healthy["anomalies_detected"] is False
    assert healthy["escalation_triggered"] is False
    assert len(bus.published_events) == 0

    # Degraded/Critical sweep -> anomaly detected + publishes TOPIC_SRE_INCIDENT_DIAGNOSED
    critical = await run_operator_sweep(
        client=None,
        payload={
            "use_mock": True,
            "mock_services": {"ops-agent-service": "unreachable", "rag-service": "ok"},
            "mock_dlq_count": 3,
            "mock_alerts": [{"alertname": "DLQSpike", "severity": "critical"}],
        },
        event_bus=bus,
    )
    assert critical["status"] == "critical"
    assert critical["anomalies_detected"] is True
    assert critical["escalation_triggered"] is True
    assert critical["unhealthy_services"] == ["ops-agent-service"]
    assert len(bus.published_events) == 1
    assert bus.published_events[0][0] == TOPIC_SRE_INCIDENT_DIAGNOSED

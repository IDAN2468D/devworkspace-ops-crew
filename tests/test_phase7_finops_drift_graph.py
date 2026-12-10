"""Phase 7 Step 7.3 test suite: Bi-Temporal Knowledge Graph, Governance Agents, 5 Operator Jobs & MCP Registry."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.mcp_server_service.tools_registry import (
    TOOL_REGISTRY,
    check_tool_role_permission,
    get_tool_entry,
)
from services.ops_agent_service import main as ops_main
from services.ops_agent_service.agents import build_ops_supervisor
from services.ops_agent_service.agents_governance import (
    FinOpsTokenGuardianAgent,
    MeetingIntelAgent,
    ReleaseCaptainAgent,
    SpecDriftAndDocsAgent,
)
from services.ops_agent_service.knowledge_graph import BiTemporalKnowledgeGraph
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.scheduler_service.operator_jobs import (
    DAILY_CVE_SWEEP_JOB_ID,
    OPERATOR_SWEEP_JOB_ID,
    POST_DEPLOY_CANARY_JOB_ID,
    PRE_MEETING_DOSSIER_JOB_ID,
    WEEKLY_DLQ_POSTMORTEM_JOB_ID,
    build_operator_jobs,
    dispatch_operator_job,
    register_operator_jobs,
)
from shared.events import (
    TOPIC_FINOPS_ANOMALY_DETECTED,
    TOPIC_SECURITY_CVE_VERIFIED,
    TOPIC_SPEC_DRIFT_DETECTED,
    TOPIC_SRE_INCIDENT_DIAGNOSED,
    KafkaEventBus,
)

# ---------------------------------------------------------------------------
# 1. Bi-Temporal Knowledge Graph (`knowledge_graph.py`) & HTTP Endpoint
# ---------------------------------------------------------------------------


def test_bitemporal_knowledge_graph_time_travel_and_expiry():
    graph = BiTemporalKnowledgeGraph()
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(days=10)
    t2 = t0 + timedelta(days=20)
    t3 = t0 + timedelta(days=30)

    graph.add_edge("service:api-gateway", "owned_by", "owner:team-a", valid_from=t0)
    assert graph.expire_edge("service:api-gateway", "owned_by", "owner:team-a", valid_to=t2) is True
    graph.add_edge("service:api-gateway", "owned_by", "owner:team-b", valid_from=t2)

    # Before t0: no active edges
    before = graph.get_neighbors("service:api-gateway", as_of=t0 - timedelta(days=1))
    assert before.edges == []

    # At t1 (between t0 and t2): owned by team-a
    at_t1 = graph.get_neighbors("service:api-gateway", as_of=t1)
    assert len(at_t1.edges) == 1
    assert at_t1.edges[0].target_entity == "owner:team-a"

    # At t3 (after t2): owned by team-b
    at_t3 = graph.get_neighbors("service:api-gateway", as_of=t3)
    assert len(at_t3.edges) == 1
    assert at_t3.edges[0].target_entity == "owner:team-b"


def test_graph_neighbors_http_endpoint(monkeypatch: pytest.MonkeyPatch):
    local_graph = BiTemporalKnowledgeGraph()
    t0 = datetime(2026, 2, 1, tzinfo=UTC)
    local_graph.seed_default_topology(valid_from=t0)
    monkeypatch.setattr(ops_main, "knowledge_graph", local_graph)

    client = TestClient(ops_main.app)
    resp = client.get(
        "/api/v1/ops/graph/neighbors",
        params={"entity": "service:ops-agent-service", "as_of": "2026-03-01T00:00:00Z"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["entity"] == "service:ops-agent-service"
    assert len(body["edges"]) >= 3


# ---------------------------------------------------------------------------
# 2. Governance Agents (`agents_governance.py`) & Phase 7 Team Registration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finops_token_guardian_anomaly_event_and_hitl(monkeypatch: pytest.MonkeyPatch):
    hitl_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "services.ops_agent_service.agents_governance._enqueue_hitl_safe",
        lambda agent, action, summary, payload: hitl_calls.append({"agent": agent, "action": action})
        or {"status": "pending_hitl", "action_type": action},
    )

    agent = FinOpsTokenGuardianAgent()
    bus = KafkaEventBus(service_name="finops-test", enabled=False)

    # Normal spend (<= 150% baseline) -> no patch, no event
    normal = await agent.analyze_and_publish(
        event_bus=bus,
        tenant_id="tenant-1",
        total_cost_usd=12.0,
        baseline_cost_usd=10.0,
        cache_hit_rate=0.75,
        top_offending_agent="OpsSupervisor",
    )
    assert normal.recommended_policy_patch is None
    assert len(bus.published_events) == 0

    # Anomaly (> 150% baseline) -> patch + HITL + Kafka event
    anomaly = await agent.analyze_and_publish(
        event_bus=bus,
        tenant_id="tenant-1",
        total_cost_usd=22.5,
        baseline_cost_usd=10.0,
        cache_hit_rate=0.25,
        top_offending_agent="OpsSupervisor",
    )
    assert anomaly.recommended_policy_patch is not None
    assert len(hitl_calls) == 1
    assert hitl_calls[0]["action"] == "finops_router_policy_update"
    assert len(bus.published_events) == 1
    assert bus.published_events[0][0] == TOPIC_FINOPS_ANOMALY_DETECTED


@pytest.mark.asyncio
async def test_spec_drift_release_captain_and_meeting_intel_agents(monkeypatch: pytest.MonkeyPatch):
    hitl_calls: list[str] = []
    monkeypatch.setattr(
        "services.ops_agent_service.agents_governance._enqueue_hitl_safe",
        lambda agent, action, summary, payload: hitl_calls.append(action) or {"status": "pending_hitl"},
    )

    bus = KafkaEventBus(service_name="gov-test", enabled=False)

    # SpecDriftAndDocsAgent
    drift_agent = SpecDriftAndDocsAgent()
    drift_report = await drift_agent.inspect_and_publish(
        event_bus=bus,
        drifted_files=["services/ops_agent_service/new_mod.py"],
        line_limit_violations=[{"file": "new_mod.py", "lines": 230, "max_lines": 200}],
        missing_spec_updates=["SPEC.md"],
        pr_number=42,
    )
    assert drift_report.pr_number == 42
    assert "docs_drift_pr" in hitl_calls
    assert bus.published_events[0][0] == TOPIC_SPEC_DRIFT_DETECTED

    # ReleaseCaptainAgent: blocked when HIGH HITL > 0 or DLQ > 0
    captain = ReleaseCaptainAgent()
    blocked_hitl = captain.evaluate_readiness(
        version="v7.0.0", evals_passed=True, tests_passed=True, open_high_hitl=1, dlq_count=0
    )
    assert blocked_hitl.ready is False
    assert "release_publish_tag" not in hitl_calls

    blocked_dlq = captain.evaluate_readiness(
        version="v7.0.0", evals_passed=True, tests_passed=True, open_high_hitl=0, dlq_count=2
    )
    assert blocked_dlq.ready is False

    # Ready when green -> queues HIGH-risk release_publish_tag
    ready = captain.evaluate_readiness(
        version="v7.0.0", evals_passed=True, tests_passed=True, open_high_hitl=0, dlq_count=0
    )
    assert ready.ready is True
    assert "release_publish_tag" in hitl_calls

    # Post-deploy canary verification
    assert captain.verify_post_deploy_canary("api-gateway", error_rate_5xx=0.01, p95_latency_ms=150)["recommended_action"] == "promote"
    assert captain.verify_post_deploy_canary("api-gateway", error_rate_5xx=0.12, p95_latency_ms=150)["recommended_action"] == "rollback"

    # MeetingIntelAgent
    meeting_agent = MeetingIntelAgent()
    summary = meeting_agent.distill_transcript(
        meeting_id="mtg-7",
        title="Phase 7 Launch Review",
        transcript="DECISION: Ship Phase 7 behind feature flags.\nACTION: Update Grafana alert rules.\nהוחלט: להפעיל HITL לכל Rollback.\nמשימה: לבדוק Canary לאחר פריסה.",
    )
    assert len(summary.decisions) == 2
    assert len(summary.action_items) == 2
    assert "gmail_draft" in hitl_calls


def test_ops_supervisor_registers_all_7_phase7_agents_when_enabled():
    bundle = MCPToolBundle()
    team = build_ops_supervisor(bundle, mode="tasks", include_phase7_agents=True)
    member_names = {m.name for m in team.members}
    assert {
        "IncidentSREAgent",
        "AppSecTriageAgent",
        "FalsifierAgent",
        "FinOpsTokenGuardianAgent",
        "SpecDriftAndDocsAgent",
        "ReleaseCaptainAgent",
        "MeetingIntelAgent",
    }.issubset(member_names)


# ---------------------------------------------------------------------------
# 3. All 5 Proactive Operator Workflows (`operator_jobs.py`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_all_five_proactive_operator_jobs():
    jobs = build_operator_jobs()
    expected_ids = {
        OPERATOR_SWEEP_JOB_ID,
        PRE_MEETING_DOSSIER_JOB_ID,
        WEEKLY_DLQ_POSTMORTEM_JOB_ID,
        DAILY_CVE_SWEEP_JOB_ID,
        POST_DEPLOY_CANARY_JOB_ID,
    }
    assert set(jobs.keys()) == expected_ids

    store: dict[str, Any] = {}
    assert set(register_operator_jobs(store)) == expected_ids
    assert register_operator_jobs(store) == []

    bus = KafkaEventBus(service_name="sched-p7-test", enabled=False)

    # 1. operator_sweep
    sweep = await dispatch_operator_job("operator_sweep", payload={"use_mock": True, "mock_dlq_count": 0}, event_bus=bus)
    assert sweep["status"] == "healthy"

    # 2. pre_meeting_dossier
    dossier = await dispatch_operator_job(
        "pre_meeting_dossier",
        payload={"meeting": {"meeting_id": "m1", "title": "SRE Sync", "attendees": ["a@b.io"]}},
        event_bus=bus,
    )
    assert dossier["job"] == "pre_meeting_dossier"
    assert dossier["title"] == "SRE Sync"

    # 3. weekly_dlq_postmortem
    dlq_res = await dispatch_operator_job(
        "weekly_dlq_postmortem",
        payload={"mock_dlq_events": [{"original_topic": "ops.run.completed", "error": "timeout"}]},
        event_bus=bus,
    )
    assert dlq_res["total_dlq_events"] == 1
    assert dlq_res["eval_scenarios_generated"] == 1

    # 4. daily_cve_sweep
    cve_res = await dispatch_operator_job(
        "daily_cve_sweep",
        payload={"requirements_path": "requirements.txt", "live": False, "services": ["api-gateway"]},
        event_bus=bus,
    )
    assert cve_res["job"] == "daily_cve_sweep"
    assert cve_res["event_published"] is True
    assert any(topic == TOPIC_SECURITY_CVE_VERIFIED for topic, _ in bus.published_events)

    # 5. post_deploy_canary (unhealthy -> rollback + event)
    canary = await dispatch_operator_job(
        "post_deploy_canary",
        payload={"service_name": "ops-agent-service", "mock_error_rate": 0.15, "max_error_rate": 0.05, "use_mock": True},
        event_bus=bus,
    )
    assert canary["canary_healthy"] is False
    assert canary["recommendation"] == "rollback"
    assert any(topic == TOPIC_SRE_INCIDENT_DIAGNOSED for topic, _ in bus.published_events)


# ---------------------------------------------------------------------------
# 4. MCP Tools Registry: 6 New Phase 7 Tools + RBAC Enforcement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_registry_phase7_tools_callable_and_rbac_enforced():
    phase7_tools = (
        "query_prometheus_instant",
        "query_tempo_traces",
        "check_service_graph",
        "scan_dependencies_osv",
        "check_ingress_reachability",
        "verify_spec_drift",
    )
    assert len(TOOL_REGISTRY) == 27
    for name in phase7_tools:
        entry = get_tool_entry(name)
        assert entry is not None
        assert check_tool_role_permission("viewer", name) is True
        assert check_tool_role_permission("developer", name) is True
        assert check_tool_role_permission("admin", name) is True
        assert check_tool_role_permission("guest", name) is False

    # Verify offline execution via registry functions
    prom = await TOOL_REGISTRY["query_prometheus_instant"]["fn"]("up", use_mock=True)
    assert prom["status"] == "success"
    reach = await TOOL_REGISTRY["check_ingress_reachability"]["fn"]("api-gateway")
    assert reach["exposed_in_ingress"] is True

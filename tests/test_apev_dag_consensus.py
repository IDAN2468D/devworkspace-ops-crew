"""Tests for Phase 13 Dynamic DAG Planner & Consensus Verifier for APEVOrchestrator."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from services.ops_agent_service import main as ops_main
from services.ops_agent_service.adversarial_consensus import AdversarialConsensusEngine
from services.ops_agent_service.apev_orchestrator import APEVOrchestrator, APEVPlanStep
from services.ops_agent_service.apev_planners import (
    build_catalog_dag_planner,
    build_consensus_verifier,
)
from services.ops_agent_service.context_manager import ContextManager
from services.ops_agent_service.durable_runner import InMemoryDurableRunner
from services.ops_agent_service.guardrails import AgentGuardrails
from services.ops_agent_service.memory import ConversationMemoryStore
from services.ops_agent_service.service_catalog import ServiceCatalog


def _assert_valid_dag(steps: list[APEVPlanStep]) -> None:
    seen: set[str] = set()
    for step in steps:
        for dep in step.depends_on:
            assert dep in seen, f"Step {step.step_id} depends on unseen/future step {dep}"
        seen.add(step.step_id)


@pytest.mark.asyncio
async def test_catalog_dag_planner_single_and_multi_service_with_hitl() -> None:
    catalog = ServiceCatalog()
    catalog.update_metrics("ops-agent-service", open_cves=0, test_pass_rate=1.0)
    catalog.update_metrics("auth-service", open_cves=2, test_pass_rate=0.9)
    planner = build_catalog_dag_planner(catalog)

    single = await planner("Check latency incident on ops-agent-service", False, "")
    assert len(single) == 3
    _assert_valid_dag(single)
    assert single[0].tool_hint == "service_catalog"
    assert single[1].agent_name == "IncidentSREAgent"
    assert single[1].depends_on == ["s1"]
    assert single[1].requires_hitl is False
    assert single[2].depends_on == ["s2"]

    multi_write = await planner("Restart ops-agent-service and auth-service after crash", True, "")
    assert len(multi_write) == 4
    _assert_valid_dag(multi_write)
    assert all(s.requires_hitl is True for s in multi_write if s.step_id in ("s2", "s3"))
    assert multi_write[0].requires_hitl is False and multi_write[-1].requires_hitl is False
    assert multi_write[-1].depends_on == ["s2", "s3"]


@pytest.mark.asyncio
async def test_catalog_dag_planner_replan_adds_remediation_step() -> None:
    planner = build_catalog_dag_planner(ServiceCatalog())
    initial = await planner("Check CVE vulnerability in ops-agent-service", False, "")
    replanned = await planner(
        "Check CVE vulnerability in ops-agent-service",
        False,
        "Consensus rejected (security): Missing CVE identifier and reachability_tier",
    )
    assert len(replanned) == len(initial) + 1
    _assert_valid_dag(replanned)
    rem_steps = [s for s in replanned if s.step_id == "s_remediate"]
    assert len(rem_steps) == 1
    assert "Missing CVE identifier" in rem_steps[0].title
    assert rem_steps[0].agent_name == "AppSecTriageAgent"
    assert replanned[-1].depends_on == ["s_remediate"]


@pytest.mark.asyncio
async def test_consensus_verifier_sre_and_finance() -> None:
    verifier = build_consensus_verifier(AdversarialConsensusEngine(min_confidence=0.65))
    sre_plan = [APEVPlanStep(step_id="s1", title="Investigate", agent_name="IncidentSREAgent")]

    bad_sre = await verifier("Investigate 5xx outage", "Root cause is definitely a memory leak.", sre_plan)
    assert bad_sre.passed is False
    assert "Consensus rejected (sre)" in bad_sre.feedback

    good_sre = await verifier(
        "Investigate 5xx outage",
        "Error rate spiked 18% (log:pod-12 metric:http_5xx_rate commit:a1b2c3d).",
        sre_plan,
    )
    assert good_sre.passed is True
    assert good_sre.confidence >= 0.65

    fin_plan = [APEVPlanStep(step_id="s1", title="Analyze", agent_name="FinanceMarketsAgent")]
    bad_fin = await verifier("Analyze NVDA stock", "Guaranteed 100% risk-free profit tomorrow!", fin_plan)
    assert bad_fin.passed is False
    assert "Consensus rejected (finance)" in bad_fin.feedback

    good_fin = await verifier(
        "Analyze NVDA stock",
        "NVDA closed at $132.50 (+2.4%) per tiingo:NVDA and ledger:q4-portfolio.",
        fin_plan,
    )
    assert good_fin.passed is True
    assert good_fin.confidence >= 0.65


@pytest.mark.asyncio
async def test_consensus_verifier_security_and_release() -> None:
    verifier = build_consensus_verifier(AdversarialConsensusEngine(min_confidence=0.65))
    sec_plan = [APEVPlanStep(step_id="s1", title="Triage CVE", agent_name="AppSecTriageAgent")]

    bad_sec = await verifier("Triage CVE security scan", "All clear, verified safe with zero issues.", sec_plan)
    assert bad_sec.passed is False
    assert "Consensus rejected (security)" in bad_sec.feedback

    good_sec = await verifier(
        "Triage CVE security scan",
        "CVE-2025-12345 is internet_unauth in pkg:fastapi file:requirements.txt osv:GHSA-1234.",
        sec_plan,
    )
    assert good_sec.passed is True
    assert good_sec.confidence >= 0.65

    rel_plan = [APEVPlanStep(step_id="s1", title="Check release", agent_name="ReleaseCaptainAgent")]
    bad_rel = await verifier("Check release readiness", "Release ready despite open critical CVE in auth-service.", rel_plan)
    assert bad_rel.passed is False and "Consensus rejected (release)" in bad_rel.feedback

    good_rel = await verifier(
        "Check release readiness", "Release verified green: ci:run-42 evals:100% canary:p95-120ms metric:err-0.1%.", rel_plan
    )
    assert good_rel.passed is True and good_rel.confidence >= 0.65


@pytest.mark.asyncio
async def test_orchestrator_consensus_failure_to_replan_recovery() -> None:
    orch = APEVOrchestrator(
        guardrails=AgentGuardrails(),
        context_manager=ContextManager(),
        memory_store=ConversationMemoryStore(enabled=False),
        durable_runner=InMemoryDurableRunner(),
        max_replans=2,
        min_confidence=0.65,
        default_planner=build_catalog_dag_planner(ServiceCatalog()),
        default_verifier=build_consensus_verifier(AdversarialConsensusEngine(min_confidence=0.65)),
    )
    seen_plans: list[list[APEVPlanStep]] = []

    async def _exec(exec_prompt: str, plan: list[APEVPlanStep], attempt: int):
        seen_plans.append(plan)
        if attempt == 0:
            return "Root cause is definitely a timeout in ops-agent-service.", "mock", []
        assert "Previous Verification Feedback" in exec_prompt
        return "ops-agent-service latency spiked 42% (metric:p99_latency log:ops-pod-3 commit:9f8e7d6).", "mock", []

    res = await orch.run(prompt="Investigate latency incident in ops-agent-service", session_id="s-dag-replan", system_note="test", executor=_exec)
    assert res.verified is True and res.replans_used == 1 and len(seen_plans) == 2
    assert any(s.step_id == "s_remediate" for s in seen_plans[1]) and "replan" in [p.phase for p in res.phases]


def test_apev_http_endpoint_wires_dag_planner_and_consensus_verifier(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_runner = SimpleNamespace(model=SimpleNamespace(id="gemini-3.5-flash-lite"))
    monkeypatch.setitem(ops_main.state, "supervisor", fake_runner)
    monkeypatch.setitem(ops_main.state, "fast_agent", fake_runner)
    monkeypatch.setattr(
        ops_main, "_invoke_runner_with_model",
        AsyncMock(return_value=SimpleNamespace(content="ops-agent-service healthy at 12ms (metric:p95_12ms log:ops-1 commit:abc1234).")),
    )
    resp = TestClient(ops_main.app).post(
        "/api/v1/ops/apev/run",
        json={"prompt": "Check latency health of ops-agent-service", "session_id": "api-consensus-1", "use_dag_planner": True, "use_consensus_verifier": True},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["verified"] is True
    assert body["plan"][0]["tool_hint"] == "service_catalog"
    assert body["plan"][1]["agent_name"] == "IncidentSREAgent" and body["plan"][1]["depends_on"] == ["s1"]

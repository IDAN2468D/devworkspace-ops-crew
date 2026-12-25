"""Unit tests for Phase 30B: Agent Loop & Denial-of-Wallet (DoW) Guard (MCP #71)."""

from __future__ import annotations

from services.mcp_server_service.tools_loop_guard import agent_loop_dow_guard
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.ops_agent_service.loop_guard import AgentLoopGuard
from shared.observability import InMemoryMetricsRegistry
from shared.schemas_phase30_loop_guard import LoopGuardStepInput


def test_phase30b_registry_and_rbac() -> None:
    assert len(TOOL_REGISTRY) == 84
    assert "agent_loop_dow_guard" in TOOL_REGISTRY
    assert check_tool_role_permission("viewer", "agent_loop_dow_guard", {"action": "weekly_burn_report"}) is True
    assert check_tool_role_permission("viewer", "agent_loop_dow_guard", {"action": "propose_quarantine_release"}) is False
    assert check_tool_role_permission("developer", "agent_loop_dow_guard", {"action": "propose_quarantine_release"}) is True


def test_duplicate_tool_call_loop_trips_quarantine() -> None:
    registry = InMemoryMetricsRegistry()
    guard = AgentLoopGuard(max_identical_calls=3, registry=registry)
    step = LoopGuardStepInput(
        run_id="run-dup-1",
        tenant_id="default",
        agent_name="OpsSupervisor",
        tool_name="search_workspace_hybrid",
        tool_args={"query": "auth"},
        step_usd=0.01,
    )
    assert guard.evaluate_step(step).action == "allow"
    assert guard.evaluate_step(step).action == "allow"
    third = guard.evaluate_step(step)
    assert third.action == "quarantine"
    assert third.reason == "DUPLICATE_TOOL_LOOP"
    assert third.quarantined is True
    assert third.event_topic == "agent.loop.quarantined"
    assert any(topic == "agent.loop.quarantined" for topic, _ in guard.emitted_events)


def test_agent_ping_pong_loop_trips_quarantine() -> None:
    guard = AgentLoopGuard()
    d1 = guard.evaluate_step(LoopGuardStepInput(run_id="run-pp-1", agent_name="OpsSupervisor", target_agent="IncidentSREAgent"))
    d2 = guard.evaluate_step(LoopGuardStepInput(run_id="run-pp-1", agent_name="IncidentSREAgent", target_agent="OpsSupervisor"))
    d3 = guard.evaluate_step(LoopGuardStepInput(run_id="run-pp-1", agent_name="OpsSupervisor", target_agent="IncidentSREAgent"))
    assert d1.action == "allow"
    assert d2.action == "allow"
    assert d3.action == "quarantine"
    assert d3.reason == "AGENT_PING_PONG_LOOP"
    assert d3.quarantined is True


def test_cron_usd_cap_and_prompt_cache_busting() -> None:
    guard = AgentLoopGuard(cron_max_run_usd=0.25, cache_miss_streak_limit=4)

    # Overnight cron exceeding $0.25 -> quarantine
    d_cron = guard.evaluate_step(
        LoopGuardStepInput(run_id="run-cron-1", agent_name="NightSweeper", mode="cron", step_usd=0.26)
    )
    assert d_cron.action == "quarantine"
    assert d_cron.reason == "RUN_USD_CAP_EXCEEDED"
    assert d_cron.event_topic == "agent.dow.alert"

    # 4 consecutive low cache_hit_ratio turns -> warn PROMPT_CACHE_BUSTING
    for idx in range(3):
        res = guard.evaluate_step(
            LoopGuardStepInput(run_id="run-cache-1", agent_name="FinOpsAgent", step_usd=0.01, cache_hit_ratio=0.05)
        )
        assert res.action == "allow", f"unexpected action at turn {idx + 1}"
    fourth = guard.evaluate_step(
        LoopGuardStepInput(run_id="run-cache-1", agent_name="FinOpsAgent", step_usd=0.01, cache_hit_ratio=0.05)
    )
    assert fourth.action == "warn"
    assert fourth.reason == "PROMPT_CACHE_BUSTING"
    assert fourth.quarantined is False
    assert fourth.event_topic == "agent.dow.alert"


def test_mcp_tool_agent_loop_dow_guard_contract() -> None:
    guard = AgentLoopGuard(cron_max_run_usd=0.25)
    guard.evaluate_step(LoopGuardStepInput(run_id="run-999", tenant_id="default", agent_name="NightSweeper", mode="cron", step_usd=0.30))

    session = agent_loop_dow_guard(action="inspect_session", run_id="run-999", caller_role="viewer", guard=guard)
    assert session["ok"] is True
    assert session["read_only"] is True
    assert session["found"] is True
    assert session["session"]["quarantined"] is True

    report = agent_loop_dow_guard(action="weekly_burn_report", tenant_id="default", caller_role="viewer", guard=guard)
    assert report["ok"] is True
    assert report["read_only"] is True
    assert report["quarantined_runs"] == 1
    assert report["total_usd"] >= 0.30
    assert report["top_burn_agents"][0]["agent"] == "NightSweeper"

    # Viewer cannot propose quarantine release
    denied = agent_loop_dow_guard(action="propose_quarantine_release", run_id="run-999", caller_role="viewer", guard=guard)
    assert denied["ok"] is False
    assert denied["status_code"] == 403
    assert denied["error_code"] == "FORBIDDEN"

    # Developer gets HITL draft (never auto-executed)
    sink: list[dict] = []
    draft = agent_loop_dow_guard(
        action="propose_quarantine_release",
        run_id="run-999",
        reason="Fixed loop prompt",
        caller_role="developer",
        guard=guard,
        event_sink=sink,
    )
    assert draft["ok"] is True
    assert draft["hitl_required"] is True
    assert draft["executed"] is False
    assert draft["allow_auto_approve"] is False
    assert draft["approval_action"] == "agent_quarantine_release"

    # Unsupported action -> 400
    invalid = agent_loop_dow_guard(action="disable_guard", run_id="run-999", caller_role="admin", guard=guard)
    assert invalid["ok"] is False
    assert invalid["status_code"] == 400
    assert invalid["error_code"] == "INVALID_ACTION"

"""Phase 17 Track 5 tests: per-tenant token hard-caps, auto-downgrade, halts, and metrics."""

from __future__ import annotations

import pytest

from services.ops_agent_service.budget_enforcer import (
    METRIC_DOWNGRADES,
    METRIC_HALTS,
    METRIC_UTIL,
    TenantBudgetHaltedError,
    TokenBudgetEnforcer,
)
from services.ops_agent_service.model_router import ModelRouter
from services.ops_agent_service.telemetry import AgentTelemetryTracker
from shared.events_topics import TOPIC_BUDGET_THRESHOLD_BREACHED
from shared.observability import InMemoryMetricsRegistry


def test_budget_enforcer_allow_downgrade_halt_and_metrics() -> None:
    reg = InMemoryMetricsRegistry()
    enforcer = TokenBudgetEnforcer(
        tenant_daily_cap=1000,
        run_token_cap=500,
        downgrade_threshold_pct=75.0,
        registry=reg,
    )

    # <75% -> allow
    d_allow = enforcer.evaluate_budget("tenant-a", "run-1", 100, active_model="gemini-2.5-pro")
    assert d_allow.action == "allow" and d_allow.active_model == "gemini-2.5-pro"

    # 75%..99% -> auto-downgrade to gemini-3.5-flash-lite + kafka event
    enforcer.record_usage("tenant-a", "run-1", 300)
    d_down = enforcer.evaluate_budget("tenant-a", "run-1", 100, active_model="gemini-2.5-pro")
    assert d_down.action == "downgrade" and d_down.active_model == "gemini-3.5-flash-lite"
    assert enforcer.emitted_events[-1][0] == TOPIC_BUDGET_THRESHOLD_BREACHED

    # >=100% -> halt + HITL budget_cap_expansion request
    enforcer.record_usage("tenant-a", "run-1", 250)
    d_halt = enforcer.evaluate_budget("tenant-a", "run-1", 10, active_model="gemini-2.5-pro")
    assert d_halt.action == "halt"
    assert len(enforcer.hitl_requests) == 1
    assert enforcer.hitl_requests[0]["action_type"] == "budget_cap_expansion"
    assert enforcer.hitl_requests[0]["allow_auto_approve"] is False

    # Tenant B remains isolated
    d_b = enforcer.evaluate_budget("tenant-b", "run-b", 50, active_model="gemini-2.5-pro")
    assert d_b.action == "allow"

    prom = reg.render_prometheus()
    assert METRIC_UTIL in prom and "# TYPE ops_tenant_budget_utilization_ratio gauge" in prom
    assert METRIC_DOWNGRADES in prom and METRIC_HALTS in prom


@pytest.mark.asyncio
async def test_model_router_auto_downgrades_and_halts_with_telemetry() -> None:
    reg = InMemoryMetricsRegistry()
    enforcer = TokenBudgetEnforcer(tenant_daily_cap=1000, run_token_cap=400, registry=reg)
    tracker = AgentTelemetryTracker("ops-agent-service", registry=reg, budget_enforcer=enforcer)
    router = ModelRouter(models=["gemini-2.5-pro", "gemini-3.5-flash"], budget_enforcer=enforcer, registry=reg)

    enforcer.record_usage("tenant-x", "run-x", 320)  # 80% of run_token_cap
    called: list[str] = []

    async def fake_invoke(model_id: str) -> str:
        called.append(model_id)
        return "ok"

    res = await router.execute(fake_invoke, tenant_id="tenant-x", run_id="run-x", estimated_tokens=20)
    assert res.model_used == "gemini-3.5-flash-lite"
    assert called[0] == "gemini-3.5-flash-lite"

    tracker.record_run(
        model_name=res.model_used,
        prompt_text="word " * 100,
        output_text="ok",
        latency_seconds=0.1,
        tenant_id="tenant-x",
        run_id="run-x",
    )
    with pytest.raises(TenantBudgetHaltedError) as exc_info:
        await router.execute(fake_invoke, tenant_id="tenant-x", run_id="run-x", estimated_tokens=200)
    assert exc_info.value.hitl_request["action_type"] == "budget_cap_expansion"

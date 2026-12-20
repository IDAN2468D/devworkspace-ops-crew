"""Phase 17 Track 4 tests: closed-loop prompt optimizer, shadow isolation, and HITL policy."""

from __future__ import annotations

from typing import Any

import pytest

from services.hitl_service.policy_engine import HITLPolicyEngine
from services.ops_agent_service.prompt_optimizer import (
    ClosedLoopPromptOptimizer,
    generate_prompt_candidates,
)


def test_hitl_policy_gates_prompt_promote_proposal_without_auto_approve() -> None:
    engine = HITLPolicyEngine()
    rule = engine.get_rule("prompt_promote_proposal")
    assert rule.risk_level.value == "MEDIUM"
    assert rule.allow_auto_approve is False
    assert rule.ttl_seconds == 3600

    budget_rule = engine.get_rule("budget_cap_expansion")
    assert budget_rule.risk_level.value == "HIGH"
    assert budget_rule.allow_auto_approve is False


def test_generate_prompt_candidates_caps_at_three() -> None:
    cands = generate_prompt_candidates("OpsSupervisor", "Base prompt", ["hallucination"], max_candidates=10)
    assert len(cands) == 3
    labels = [lbl for lbl, _ in cands]
    assert "grounded_citations" in labels


@pytest.mark.asyncio
async def test_prompt_optimizer_promotes_winning_candidate_to_hitl_only() -> None:
    submitted: list[dict[str, Any]] = []

    async def fake_hitl(payload: dict[str, Any]) -> dict[str, Any]:
        submitted.append(payload)
        return {"action_id": "act-opt-1", "status": "pending"}

    opt = ClosedLoopPromptOptimizer(min_gain=0.05, hitl_submit_fn=fake_hitl)
    ignored = await opt.handle_drift_event("ops.run.completed", {"agent_name": "OpsSupervisor"})
    assert ignored["handled"] is False

    res = await opt.handle_drift_event(
        "eval.regression.detected",
        {"agent_name": "OpsSupervisor", "baseline_score": 0.70, "failure_patterns": ["missing_citation"]},
    )
    assert res["handled"] is True and res["promoted_to_hitl"] is True
    assert len(res["evaluated"]) == 3
    assert res["proposal"]["status"] == "pending_hitl"
    assert res["proposal"]["candidate_score"] - res["proposal"]["baseline_score"] >= 0.05
    assert len(submitted) == 1
    assert submitted[0]["action_type"] == "prompt_promote_proposal"
    assert submitted[0]["allow_auto_approve"] is False
    assert submitted[0]["risk_level"] == "MEDIUM"


@pytest.mark.asyncio
async def test_prompt_optimizer_discards_low_gain_or_security_regression() -> None:
    submitted: list[dict[str, Any]] = []

    async def fake_hitl(payload: dict[str, Any]) -> dict[str, Any]:
        submitted.append(payload)
        return {"action_id": "should-not-happen"}

    # Below +0.05 gain
    low_opt = ClosedLoopPromptOptimizer(min_gain=0.05, eval_fn=lambda _lbl, _p: (0.72, True), hitl_submit_fn=fake_hitl)
    r_low = await low_opt.handle_drift_event("eval.online.drift_detected", {"baseline_score": 0.70})
    assert r_low["promoted_to_hitl"] is False and r_low["proposal"]["status"] == "discarded"
    assert submitted == []

    # High score but security regression
    sec_opt = ClosedLoopPromptOptimizer(min_gain=0.05, eval_fn=lambda _lbl, _p: (0.99, False), hitl_submit_fn=fake_hitl)
    r_sec = await sec_opt.handle_drift_event("eval.regression.detected", {"baseline_score": 0.70})
    assert r_sec["promoted_to_hitl"] is False and r_sec["proposal"]["status"] == "discarded"
    assert submitted == []

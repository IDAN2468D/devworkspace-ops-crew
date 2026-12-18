"""Phase 14 Offline Unit Tests: EvalAndPromptQualityAgent."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from agno.models.google import Gemini

from services.ops_agent_service.agents_eval_quality import (
    PROPOSAL_ACTION_TYPE,
    analyze_hitl_feedback_loop,
    analyze_hitl_feedback_tool,
    build_eval_quality_agent,
)


def test_analyze_hitl_feedback_loop_offline_fallback_and_hitl_gating(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "services.ops_agent_service.agents_eval_quality.httpx.get",
        lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )
    monkeypatch.setattr(
        "services.ops_agent_service.agents_eval_quality.httpx.post",
        lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )

    result = analyze_hitl_feedback_loop(actions=None, lookback_hours=48, tenant_id="acme")
    assert result["mode"] == "in_memory_fallback"
    assert result["auto_applied"] is False
    assert result["analyzed_actions_count"] == 3
    assert len(result["clusters"]) == 2
    assert result["clusters"][0]["agent_name"] == "PRReviewAgent"
    assert result["clusters"][0]["count"] == 2
    assert len(result["proposals"]) == 2
    assert len(result["hitl_action_ids"]) == 2
    for prop in result["proposals"]:
        assert prop["auto_applied"] is False
        assert prop["prompt_patch"]
        assert prop["policy_rule_suggestion"]
        assert prop["eval_regression_case"]["agent_name"] == prop["agent_name"]
        assert prop["hitl_submission"]["action_type"] == PROPOSAL_ACTION_TYPE
        assert prop["hitl_submission"]["status"] == "pending_hitl"
        assert prop["hitl_submission"]["backend"] == "in_memory_fallback"


def test_analyze_hitl_feedback_loop_filters_plain_approved_and_posts_to_hitl(monkeypatch: pytest.MonkeyPatch) -> None:
    posted: list[dict[str, Any]] = []

    class _PostResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"action_id": "hitl_live_42"}

    def _fake_post(url: str, json: dict[str, Any], headers: dict[str, str], timeout: float) -> _PostResp:
        posted.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return _PostResp()

    monkeypatch.setattr("services.ops_agent_service.agents_eval_quality.httpx.post", _fake_post)

    sample_actions = [
        {"agent_name": "WorkspaceOpsAgent", "action_type": "send_email", "status": "approved", "edited": False},
        {
            "agent_name": "WorkspaceOpsAgent",
            "action_type": "send_email",
            "status": "rejected",
            "decision_note": "Always confirm recipient domain first",
        },
        {
            "agent_name": "WorkspaceOpsAgent",
            "action_type": "send_email",
            "status": "approved",
            "edited": True,
            "decision_note": "Use formal Hebrew tone",
        },
    ]

    result = analyze_hitl_feedback_loop(actions=sample_actions, tenant_id="tenant-q")
    assert result["mode"] == "provided"
    assert result["analyzed_actions_count"] == 2
    assert len(result["proposals"]) == 1
    assert len(posted) == 1
    assert posted[0]["url"].endswith("/api/v1/hitl/enqueue")
    assert posted[0]["json"]["action_type"] == PROPOSAL_ACTION_TYPE
    assert posted[0]["json"]["payload"]["auto_applied"] is False
    assert posted[0]["headers"]["X-Tenant-ID"] == "tenant-q"
    assert result["hitl_action_ids"] == ["hitl_live_42"]


def test_analyze_hitl_feedback_live_get_and_agent_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    class _GetResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "actions": [
                    {
                        "agent_name": "IncidentSREAgent",
                        "action_type": "sre_deployment_rollback",
                        "decision": "rejected",
                        "decision_note": "Check canary metrics before rollback",
                    },
                    {"agent_name": "IncidentSREAgent", "action_type": "sre_deployment_rollback", "decision": "approved"},
                ]
            }

    monkeypatch.setattr("services.ops_agent_service.agents_eval_quality.httpx.get", lambda *a, **k: _GetResp())
    monkeypatch.setattr(
        "services.ops_agent_service.agents_eval_quality.httpx.post",
        lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )

    raw = analyze_hitl_feedback_tool(lookback_hours=12, tenant_id="tenant-live")
    parsed = json.loads(raw)
    assert parsed["mode"] == "hitl_service"
    assert parsed["analyzed_actions_count"] == 1
    assert parsed["auto_applied"] is False

    model = Gemini(id="gemini-3.5-flash-lite", api_key="test-key")
    agent = build_eval_quality_agent(model)
    assert agent.name == "EvalAndPromptQualityAgent"
    assert len(agent.tools) == 1

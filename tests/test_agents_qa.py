"""Offline tests for Phase 14 QAPlaywrightAndE2EAgent."""

from __future__ import annotations

import json
from types import SimpleNamespace

from services.ops_agent_service.agents_qa import (
    build_qa_e2e_agent,
    run_e2e_smoke_audit,
)
from services.ops_agent_service.mcp_connectors import MCPToolBundle


def test_e2e_smoke_audit_passes_on_healthy_offline_defaults() -> None:
    res = run_e2e_smoke_audit("http://localhost:8000/health", "ops-agent-service")
    assert res["status"] == "pass"
    assert res["release_blocker"] is False
    assert res["http_status"] == 200
    assert res["hitl"] is None
    assert res["sentry_issues_checked"] == 1


def test_e2e_smoke_audit_blocks_on_http_500_and_queues_release_hold() -> None:
    def _failing_page(url: str) -> str:
        return json.dumps({
            "url": url, "status": 500, "console_errors": ["TypeError: undefined is not a function"],
            "network_failures": ["POST /api/v1/ops/run -> 500"],
        })

    def _empty_sentry(_svc: str, _q: str) -> str:
        return json.dumps({"issues": []})

    res = run_e2e_smoke_audit(
        "http://localhost:8000/dashboard",
        "api-gateway",
        page_inspector=_failing_page,
        sentry_searcher=_empty_sentry,
    )
    assert res["status"] == "fail"
    assert res["release_blocker"] is True
    assert any(f["category"] == "http_status" for f in res["findings"])
    assert any(f["category"] == "console_error" for f in res["findings"])
    assert res["hitl"] is not None
    assert res["hitl"]["status"] == "pending_hitl"
    assert res["hitl"]["action_type"] == "qa_release_hold"


def test_e2e_smoke_audit_single_console_error_queues_bug_issue() -> None:
    def _console_err_page(url: str) -> str:
        return json.dumps({"url": url, "status": 200, "console_errors": ["Uncaught ReferenceError"], "network_failures": []})

    def _empty_sentry(_svc: str, _q: str) -> str:
        return json.dumps({"issues": []})

    res = run_e2e_smoke_audit(
        "http://localhost:8000/app",
        "ops-agent-service",
        page_inspector=_console_err_page,
        sentry_searcher=_empty_sentry,
    )
    assert res["status"] == "fail"
    assert res["release_blocker"] is True
    assert res["hitl"] is not None
    assert res["hitl"]["action_type"] == "qa_e2e_bug_issue"


def test_e2e_smoke_audit_flags_fatal_sentry_issue_as_blocker() -> None:
    def _fatal_sentry(_svc: str, _q: str) -> str:
        return json.dumps({"issues": [{"id": "SENTRY-999", "level": "fatal", "count": 12, "title": "OOMKilled"}]})

    res = run_e2e_smoke_audit(
        "http://localhost:8000/health",
        "ops-agent-service",
        sentry_searcher=_fatal_sentry,
    )
    assert res["status"] == "fail"
    assert res["release_blocker"] is True
    assert res["hitl"] is not None
    assert res["hitl"]["action_type"] == "qa_release_hold"


def test_build_qa_e2e_agent_uses_mock_and_live_devops_tools() -> None:
    bundle = MCPToolBundle()
    agent = build_qa_e2e_agent(None, bundle)
    assert agent.name == "QAPlaywrightAndE2EAgent"
    assert len(agent.tools) == 5

    fake_pw = SimpleNamespace(name="live_playwright")
    bundle.devops.playwright = fake_pw
    live_agent = build_qa_e2e_agent(None, bundle)
    assert fake_pw in live_agent.tools

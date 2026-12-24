"""Unit tests for Feature #3: autonomous-pr-spec-drift-reviewer (Read-Only)."""

from __future__ import annotations

import asyncio

from services.mcp_server_service.tools_pr_reviewer import review_pr_spec_drift
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.pr_review_commands import handle_pr_command
from services.scheduler_service.pr_drift_reviewer import evaluate_pr_drift
from shared.rbac_matrix import _PHASE24_READ_ONLY_MCP_TOOLS


def test_pr_reviewer_registered_as_read_only_mcp_tool() -> None:
    assert "review_pr_spec_drift" in TOOL_REGISTRY
    assert "review_pr_spec_drift" in _PHASE24_READ_ONLY_MCP_TOOLS
    assert len(TOOL_REGISTRY) == 68


def test_evaluate_pr_drift_approves_clean_files() -> None:
    report = evaluate_pr_drift(
        ["docs/STATE.md", "tests/test_example.py"],
        pr_ref="#75",
        file_line_counts={"tests/test_example.py": 80},
        run_drift_check=False,
    )
    assert report.ok is True
    assert report.read_only is True
    assert report.auto_merge is False
    assert report.verdict == "approve"
    assert report.findings == []


def test_evaluate_pr_drift_blocks_frozen_legacy_app() -> None:
    report = evaluate_pr_drift(
        ["app/main.py", "services/api_gateway/main.py"],
        pr_ref="#99",
        run_drift_check=False,
    )
    assert report.ok is True
    assert report.read_only is True
    assert report.auto_merge is False
    assert report.verdict == "blocked_policy"
    assert any(f.rule == "frozen_legacy_app" and f.severity == "CRITICAL" for f in report.findings)


def test_evaluate_pr_drift_flags_line_limit_exceeded() -> None:
    report = evaluate_pr_drift(
        ["services/scheduler_service/huge_module.py"],
        pr_ref="#101",
        file_line_counts={"services/scheduler_service/huge_module.py": 245},
        run_drift_check=False,
    )
    assert report.ok is True
    assert report.auto_merge is False
    assert report.verdict == "needs_changes"
    assert any(f.rule == "line_limit_exceeded" and f.severity == "HIGH" for f in report.findings)


def test_mcp_tool_and_telegram_pr_command() -> None:
    res = review_pr_spec_drift(
        changed_files=["app/legacy.py"],
        pr_ref="#75",
        change_name=None,
    )
    assert res["ok"] is True
    assert res["read_only"] is True
    assert res["auto_merge"] is False
    assert res["verdict"] == "blocked_policy"

    sent: list[str] = []

    async def fake_send(_chat_id: str, text: str) -> None:
        sent.append(text)

    help_res = asyncio.run(handle_pr_command("chat-1", "", send_fn=fake_send))
    assert help_res["ok"] is False
    assert help_res["status_code"] == 400

    tg_res = asyncio.run(handle_pr_command("chat-1", "review #75", send_fn=fake_send))
    assert tg_res["ok"] is True
    assert tg_res["type"] == "pr_review"
    assert len(sent) == 2
    assert "auto_merge: false" in sent[-1]

"""Tests for OpenSpec drift gate MCP tool, RBAC, and SpecDriftAndDocsAgent bridge."""

from __future__ import annotations

from pathlib import Path

import pytest

from services.mcp_server_service.tools_openspec_drift import check_openspec_drift
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.ops_agent_service.openspec_drift_bridge import (
    evaluate_and_publish_openspec_drift,
    evaluate_openspec_drift,
)
from shared.events import TOPIC_SPEC_DRIFT_DETECTED, KafkaEventBus
from shared.rbac import check_mcp_tool_permission


def _seed_change(root: Path, name: str, *, with_proposal: bool = True, with_spec: bool = True) -> Path:
    change_dir = root / "openspec" / "changes" / name
    change_dir.mkdir(parents=True, exist_ok=True)
    if with_proposal:
        (change_dir / "proposal.md").write_text("# Proposal\n", encoding="utf-8")
    if with_spec:
        spec_dir = change_dir / "specs" / name
        spec_dir.mkdir(parents=True, exist_ok=True)
        (spec_dir / "spec.md").write_text("# Spec\n", encoding="utf-8")
    return change_dir


@pytest.mark.asyncio
async def test_happy_path_no_drift_and_mcp_registry_rbac(tmp_path: Path) -> None:
    _seed_change(tmp_path, "demo-change")
    assert len(TOOL_REGISTRY) == 69
    assert "check_openspec_drift" in TOOL_REGISTRY
    for role in ("viewer", "developer", "admin"):
        assert check_tool_role_permission(role, "check_openspec_drift") is True
        assert check_mcp_tool_permission(role, "check_openspec_drift") is True

    res = await check_openspec_drift(
        changed_files=["services/mcp_server_service/tools_openspec_drift.py"],
        change_name="demo-change",
        repo_root=str(tmp_path),
    )
    assert res["status"] == "ok"
    assert res["has_drift"] is False
    assert res["active_changes"] == ["demo-change"]
    assert res["drifted_files"] == []
    assert res["violations"] == []
    assert res["missing_spec_updates"] == []


@pytest.mark.asyncio
async def test_frozen_legacy_app_violation_detected(tmp_path: Path) -> None:
    _seed_change(tmp_path, "demo-change")
    res = await check_openspec_drift(
        changed_files=["app/main.py"],
        change_name="demo-change",
        repo_root=str(tmp_path),
    )
    assert res["status"] == "ok"
    assert res["has_drift"] is True
    assert "app/main.py" in res["drifted_files"]
    assert any(
        v["type"] == "frozen_path_violation" and v["path"] == "app/main.py"
        for v in res["violations"]
    )


@pytest.mark.asyncio
async def test_undocumented_service_change_and_missing_spec(tmp_path: Path) -> None:
    (tmp_path / "openspec" / "changes").mkdir(parents=True)
    res_no_change = await check_openspec_drift(
        changed_files=["services/ops_agent_service/openspec_drift_bridge.py"],
        repo_root=str(tmp_path),
    )
    assert res_no_change["status"] == "ok"
    assert res_no_change["has_drift"] is True
    assert res_no_change["missing_spec_updates"]

    _seed_change(tmp_path, "incomplete-change", with_proposal=True, with_spec=False)
    res_missing_spec = await check_openspec_drift(
        changed_files=["shared/rbac_matrix.py"],
        change_name="incomplete-change",
        repo_root=str(tmp_path),
    )
    assert res_missing_spec["status"] == "ok"
    assert res_missing_spec["has_drift"] is True
    assert "openspec/changes/incomplete-change/specs/*/spec.md" in res_missing_spec["missing_spec_updates"]


@pytest.mark.asyncio
async def test_rejects_path_traversal_and_invalid_change_name(tmp_path: Path) -> None:
    _seed_change(tmp_path, "demo-change")
    bad_change = await check_openspec_drift(
        changed_files=["services/x.py"],
        change_name="../secrets",
        repo_root=str(tmp_path),
    )
    assert bad_change["status"] == "error"
    assert bad_change["error_code"] == "INVALID_CHANGE_NAME"
    assert bad_change["has_drift"] is True

    bad_rel = await check_openspec_drift(
        changed_files=["../../etc/passwd"],
        change_name="demo-change",
        repo_root=str(tmp_path),
    )
    assert bad_rel["status"] == "error"
    assert bad_rel["error_code"] == "PATH_TRAVERSAL"

    bad_abs = await check_openspec_drift(
        changed_files=[str(tmp_path / "services" / "x.py")],
        change_name="demo-change",
        repo_root=str(tmp_path),
    )
    assert bad_abs["status"] == "error"
    assert bad_abs["error_code"] == "PATH_TRAVERSAL"


@pytest.mark.asyncio
async def test_sensitive_paths_and_secret_redaction(tmp_path: Path) -> None:
    _seed_change(tmp_path, "demo-change")
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=sk-supersecret123456\n", encoding="utf-8")

    res = await check_openspec_drift(
        changed_files=[".env", "secrets/token.txt"],
        change_name="demo-change",
        repo_root=str(tmp_path),
    )
    assert res["status"] == "ok"
    assert res["has_drift"] is True
    assert all(v["type"] == "sensitive_path_violation" for v in res["violations"])
    assert len(res["violations"]) == 2
    assert "sk-supersecret123456" not in str(res)

    leak_attempt = await check_openspec_drift(
        changed_files=["services/demo.py"],
        change_name="Bearer super-secret-token-value",
        repo_root=str(tmp_path),
    )
    assert leak_attempt["status"] == "error"
    assert leak_attempt["error_code"] == "INVALID_CHANGE_NAME"
    assert "super-secret-token-value" not in str(leak_attempt)
    assert "[REDACTED]" in leak_attempt["summary"]


@pytest.mark.asyncio
async def test_spec_drift_agent_bridge_report_and_kafka_event(tmp_path: Path) -> None:
    (tmp_path / "openspec" / "changes").mkdir(parents=True)
    drift_res = await check_openspec_drift(
        changed_files=["app/legacy.py", "services/mcp_server_service/new_mod.py"],
        repo_root=str(tmp_path),
    )
    assert drift_res["has_drift"] is True

    report = evaluate_openspec_drift(drift_res, pr_number=42, queue_hitl=False)
    assert report.pr_number == 42
    assert "app/legacy.py" in report.drifted_files
    assert "services/mcp_server_service/new_mod.py" in report.drifted_files
    assert report.missing_spec_updates
    assert report.line_limit_violations
    assert report.summary

    bus = KafkaEventBus(service_name="openspec-drift-test", enabled=False)
    published = await evaluate_and_publish_openspec_drift(
        drift_res,
        event_bus=bus,
        pr_number=42,
        queue_hitl=False,
    )
    assert published.summary == report.summary
    assert any(topic == TOPIC_SPEC_DRIFT_DETECTED for topic, _ in bus.published_events)

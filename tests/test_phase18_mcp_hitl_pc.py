"""Offline tests for Phase 18 Track 2 (MCP PC Bridge tools & HITL v2 governance)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner, should_sign_hitl_event
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.handlers_phase18 import (
    EXECUTED_PHASE18_ACTIONS,
    execute_pc_app_launch,
    execute_pc_file_organize,
    execute_pc_powershell_run,
)
from services.hitl_service.policy_engine import RiskLevel, policy_engine
from services.mcp_server_service.tools_pc_bridge import (
    InMemoryPCBridgeClient,
    pc_launch_app,
    pc_list_files,
    pc_move_or_organize_files,
    pc_run_powershell_alias,
    pc_system_stats,
)
from services.mcp_server_service.tools_registry import (
    TOOL_REGISTRY,
    check_tool_role_permission,
)
from shared.rbac import check_mcp_tool_permission, check_tool_rbac

PC_TOOLS = (
    "pc_system_stats",
    "pc_list_files",
    "pc_move_or_organize_files",
    "pc_launch_app",
    "pc_run_powershell_alias",
)


def test_mcp_registry_contains_34_tools_and_pc_rbac() -> None:
    assert len(TOOL_REGISTRY) == 73
    for tool_name in PC_TOOLS:
        assert tool_name in TOOL_REGISTRY

    # Read-only PC tools allow viewer/developer/admin
    for ro in ("pc_system_stats", "pc_list_files"):
        assert check_tool_role_permission("viewer", ro) is True
        assert check_mcp_tool_permission("viewer", ro) is True

    # Mutating PC tools block viewer and webhook triggers without HITL
    for mut in ("pc_move_or_organize_files", "pc_launch_app", "pc_run_powershell_alias"):
        assert check_tool_role_permission("viewer", mut) is False
        assert check_tool_role_permission("developer", mut) is True
        assert check_tool_role_permission("admin", mut) is True
        ok, reason = check_tool_rbac("developer", mut, trigger_source="webhook", hitl_approved=False)
        assert ok is False and "webhook_requires_hitl" in reason


@pytest.mark.asyncio
async def test_inmemory_pc_bridge_mcp_tools_flow() -> None:
    client = InMemoryPCBridgeClient()
    stats = await pc_system_stats(client=client)
    assert stats["mode"] == "in_memory_fallback" and stats["disk_free_gb"] > 0

    listed = await pc_list_files("C:/Users/dev/Downloads", client=client)
    assert listed["status"] == "ok"

    with pytest.raises(PermissionError):
        await pc_list_files("C:/Users/dev/.ssh", client=client)

    moved = await pc_move_or_organize_files(
        "C:/Users/dev/Downloads/a.pdf", "C:/Users/dev/Desktop/a.pdf", dry_run=True, client=client
    )
    assert moved["status"] == "dry_run"
    assert moved["hitl_policy"]["risk_level"] == "MEDIUM"

    launched = await pc_launch_app("vscode", dry_run=True, client=client)
    assert launched["status"] == "dry_run"
    assert launched["hitl_policy"]["risk_level"] == "MEDIUM"

    ps = await pc_run_powershell_alias("disk_usage", dry_run=True, client=client)
    assert ps["status"] == "dry_run" and ps["requires_hitl"] is True
    assert ps["hitl_policy"]["risk_level"] == "CRITICAL"
    assert ps["hitl_policy"]["allow_auto_approve"] is False

    with pytest.raises(PermissionError):
        await pc_run_powershell_alias("Invoke-Expression evil", dry_run=True, client=client)

    await client.kill(reason="stop test", triggered_by="admin")
    with pytest.raises(RuntimeError, match="Kill Switch"):
        await pc_system_stats(client=client)


def test_hitl_phase18_policies_handlers_and_ledger_signing(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep unit test 100% offline even if developer's local .env sets PC_BRIDGE_ENABLED=true
    monkeypatch.setattr("services.hitl_service.handlers_phase18._call_live_pc_bridge", lambda *a, **kw: None)
    policy_engine.reload()
    file_eval = policy_engine.evaluate("pc_file_organize", auto_approve=True)
    assert file_eval.risk_level is RiskLevel.MEDIUM
    assert file_eval.ttl_seconds == 900
    assert file_eval.auto_approve_allowed is False

    app_eval = policy_engine.evaluate("pc_app_launch", auto_approve=True)
    assert app_eval.risk_level is RiskLevel.MEDIUM
    assert app_eval.ttl_seconds == 600
    assert app_eval.auto_approve_allowed is False

    ps_eval = policy_engine.evaluate("pc_powershell_run", auto_approve=True)
    assert ps_eval.risk_level is RiskLevel.CRITICAL
    assert ps_eval.ttl_seconds == 600
    assert ps_eval.auto_approve_allowed is False
    assert ps_eval.block_reason is not None

    for action_type in ("pc_file_organize", "pc_app_launch", "pc_powershell_run"):
        assert action_type in WRITE_HANDLERS

    EXECUTED_PHASE18_ACTIONS.clear()
    preview = build_dry_run_preview("pc_powershell_run", {"command_alias": "git_status"})
    assert preview["kind"] == "phase18_pc" and preview["ledger_sign_required"] is True

    org = execute_pc_file_organize({"source_path": "C:/Users/dev/Downloads/a.txt", "dest_path": "C:/Users/dev/Desktop/a.txt"})
    assert org["organized"] is False and org["executed"] is False and org["mode"] == "dry_run"

    app_res = execute_pc_app_launch({"app_name": "notepad", "args": []})
    assert app_res["launched"] is False and app_res["executed"] is False and app_res["mode"] == "dry_run"

    with pytest.raises(HTTPException) as exc_preview:
        execute_pc_powershell_run({"command_alias": "git_status"})
    assert exc_preview.value.status_code == 400

    with pytest.raises(HTTPException) as exc_alias:
        execute_pc_powershell_run({"command_alias": "whoami", "dry_run_preview": "[DRY-RUN] bad"})
    assert exc_alias.value.status_code == 403

    ps_res = execute_pc_powershell_run(
        {"command_alias": "git_status", "dry_run_preview": preview["summary_line"]}
    )
    assert ps_res["ledger_sign_required"] is True and ps_res["shell"] is False and ps_res["executed"] is False

    # Verify CRITICAL pc_powershell_run is signed by AuditLedgerSigner
    event_payload = {
        "action_id": "act_pc_ps_01",
        "action_type": "pc_powershell_run",
        "risk_level": "CRITICAL",
        "status": "executed",
    }
    assert should_sign_hitl_event("hitl.action.decided", event_payload) is True
    signer = AuditLedgerSigner(signing_key="phase18-test-ledger-key-32-bytes!!")
    signer.append_receipt("default", "act_pc_ps_01", event_payload)
    assert signer.verify_chain("default")["valid"] is True

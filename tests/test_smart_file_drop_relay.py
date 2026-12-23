"""Tests for smart-file-drop-relay (traversal guard, allowlist, 15MB cap, RAG flag, MCP #57)."""

from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from services.local_pc_bridge.file_relay_executors import (
    list_drop_files,
    read_drop_file,
    save_drop_file,
)
from services.mcp_server_service.tools_file_relay import file_drop_relay
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services import file_relay_commands
from services.notification_service.services.file_relay_commands import handle_drop_command
from shared.events_topics import ALL_TOPICS, TOPIC_FILE_RELAYED
from shared.rbac_matrix import _ADMIN_ONLY_TOOLS, _WEBHOOK_RESTRICTED_TOOLS
from shared.schemas_file_relay import MAX_DROP_BYTES, FileDropEntry, FileDropResult


def test_registry_rbac_and_topic_wired():
    assert "file_drop_relay" in TOOL_REGISTRY
    assert "file_drop_relay" in _ADMIN_ONLY_TOOLS
    assert "file_drop_relay" in _WEBHOOK_RESTRICTED_TOOLS
    assert TOPIC_FILE_RELAYED in ALL_TOPICS


def test_rejects_path_traversal_and_executable_extensions(tmp_path: Path):
    b64 = base64.b64encode(b"hello").decode("ascii")
    trav = save_drop_file("../../Windows/System32/evil.txt", b64, drop_root=tmp_path, dry_run=False)
    assert trav.ok is False
    assert trav.error == "path_traversal_blocked"

    drive = save_drop_file("C:evil.txt", b64, drop_root=tmp_path, dry_run=False)
    assert drive.ok is False
    assert drive.error == "path_traversal_blocked"

    exe = save_drop_file("payload.ps1", b64, drop_root=tmp_path, dry_run=False)
    assert exe.ok is False
    assert exe.error == "extension_not_allowed"

    bat = save_drop_file("run.exe", b64, drop_root=tmp_path, dry_run=False)
    assert bat.ok is False
    assert bat.error == "extension_not_allowed"


def test_enforces_15mb_size_cap_and_saves_valid_pdf(tmp_path: Path):
    oversized = base64.b64encode(b"a" * (MAX_DROP_BYTES + 1)).decode("ascii")
    big_res = save_drop_file("huge.pdf", oversized, drop_root=tmp_path, dry_run=False)
    assert big_res.ok is False
    assert big_res.error == "file_too_large"
    assert big_res.status_code == 413

    pdf_b64 = base64.b64encode(b"%PDF-1.4 sample").decode("ascii")
    ok_res = save_drop_file("invoice.pdf", pdf_b64, drop_root=tmp_path, index_in_rag=True, dry_run=False)
    assert ok_res.ok is True
    assert ok_res.extension == ".pdf"
    assert ok_res.indexed is True
    assert len(ok_res.sha256_prefix) == 12
    audit = ok_res.to_audit_metadata()
    assert "content_base64" not in audit
    assert audit["indexed"] is True

    listing = list_drop_files(drop_root=tmp_path)
    assert [e.filename for e in listing.files] == ["invoice.pdf"]

    pull_gated = read_drop_file("invoice.pdf", drop_root=tmp_path, dry_run=False, hitl_approved=False)
    assert pull_gated.status == "hitl_required"
    assert pull_gated.hitl_required is True
    assert pull_gated.content_base64 is None

    pull_ok = read_drop_file("invoice.pdf", drop_root=tmp_path, dry_run=False, hitl_approved=True)
    assert pull_ok.ok is True
    assert pull_ok.content_base64 == pdf_b64


def test_mcp_tool_57_rbac_enforced():
    denied = file_drop_relay(action="list", caller_role="viewer")
    assert denied["ok"] is False
    assert denied["status_code"] == 403
    assert denied["error"] == "forbidden_admin_only"

    allowed = file_drop_relay(action="list", caller_role="admin")
    assert allowed["ok"] is True


@pytest.mark.asyncio
async def test_telegram_drop_command_rbac_and_push(tmp_path: Path):
    sent: list[str] = []

    async def _send(_cid: str, txt: str, **_kw):
        sent.append(txt)

    denied = await handle_drop_command("1", "list", user_role="viewer", send_fn=_send, drop_root=tmp_path)
    assert denied["status_code"] == 403

    b64 = base64.b64encode(b"%PDF-1.4 demo").decode("ascii")
    ok = await handle_drop_command(
        "1", f"push spec.pdf {b64} --index", user_role="admin", send_fn=_send, drop_root=tmp_path,
    )
    assert ok["ok"] is True
    assert ok["result"]["indexed"] is True


@pytest.mark.asyncio
async def test_telegram_drop_list_uses_pc_bridge_when_enabled():
    sent: list[str] = []

    async def _send(_cid: str, txt: str, **_kw):
        sent.append(txt)

    mocked_res = FileDropResult(
        ok=True, action="list", direction="list", status="ok",
        files=[FileDropEntry(filename="notes.txt", extension=".txt", byte_size=128)],
    )
    with (
        patch.object(file_relay_commands, "_should_use_pc_bridge", return_value=True),
        patch.object(file_relay_commands, "_bridge_drop_request", new=AsyncMock(return_value=mocked_res)) as mock_req,
    ):
        res = await handle_drop_command("1", "list", user_role="admin", send_fn=_send)

    assert res["ok"] is True
    assert res["via_bridge"] is True
    assert "Windows PC" in sent[0]
    assert "notes.txt" in sent[0]
    mock_req.assert_awaited_once_with("GET", "/pc/files/drop", params={"limit": 50}, action="list")

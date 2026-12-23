"""Tests for Phase 26 daily-memory-digest-and-conflict-inbox (MCP #64)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.mcp_server_service.tools_memory_conflicts import memory_conflict_review
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.memory_consolidation_service.config import MemoryConsolidationSettings
from services.memory_consolidation_service.conflict_inbox import DEFAULT_CONFLICT_INBOX
from services.memory_consolidation_service.main import create_app
from services.notification_service.services.memory_commands import handle_memory_command
from shared.events_topics import TOPIC_MEMORY_CONFLICT_RESOLVED
from shared.schemas_memory_conflicts import MemoryConflictItem


def _seed_conflict(conflict_id: str = "cf-1", tenant_id: str = "default") -> MemoryConflictItem:
    item = MemoryConflictItem(
        conflict_id=conflict_id,
        tenant_id=tenant_id,
        category="preference",
        subject_key="editor_theme",
        old_fact_id="f-old",
        old_fact_text="Light mode",
        new_fact_id="f-new",
        new_fact_text="Dark mode",
    )
    return DEFAULT_CONFLICT_INBOX.register_conflict(item)


def test_tenant_isolation_and_resolution_endpoints() -> None:
    DEFAULT_CONFLICT_INBOX.reset()
    _seed_conflict("cf-a", tenant_id="tenant-a")
    _seed_conflict("cf-b", tenant_id="tenant-b")

    cfg = MemoryConsolidationSettings(kafka_enabled=False, db_enabled=False, chroma_enabled=False)
    client = TestClient(create_app(cfg=cfg))

    list_a = client.get("/memory/conflicts", params={"tenant_id": "tenant-a"})
    assert list_a.status_code == 200
    assert list_a.json()["open_count"] == 1
    assert list_a.json()["conflicts"][0]["conflict_id"] == "cf-a"

    cross = client.post(
        "/memory/conflicts/cf-a/resolve",
        json={"decision": "keep_new", "tenant_id": "tenant-b", "role": "admin"},
    )
    assert cross.status_code == 404

    forget_denied = client.post(
        "/memory/conflicts/cf-a/resolve",
        json={"decision": "forget", "tenant_id": "tenant-a", "role": "developer"},
    )
    assert forget_denied.status_code == 403

    resolved = client.post(
        "/memory/conflicts/cf-a/resolve",
        json={"decision": "keep_new", "tenant_id": "tenant-a", "role": "admin"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["conflict"]["status"] == "resolved"
    assert resolved.json()["conflict"]["resolution"] == "keep_new"


def test_conflict_inbox_emits_metadata_event_and_mcp_64() -> None:
    DEFAULT_CONFLICT_INBOX.reset()
    _seed_conflict("cf-mcp", tenant_id="default")
    assert "memory_conflict_review" in TOOL_REGISTRY

    digest = memory_conflict_review(action="list", tenant_id="default")
    assert digest["ok"] is True
    assert digest["open_count"] == 1
    assert len(digest["conflicts"]) == 1

    events: list[dict] = []
    item, err = DEFAULT_CONFLICT_INBOX.resolve_conflict(
        "cf-mcp", decision="keep_old", tenant_id="default", role="admin", event_bus=events,
    )
    assert err is None and item is not None
    assert events[0]["topic"] == TOPIC_MEMORY_CONFLICT_RESOLVED
    assert "old_fact_text" not in events[0]["payload"]


def test_control_plane_memory_conflicts_js_dom_only() -> None:
    js_path = Path("web/control-plane/memory_conflicts.js")
    assert js_path.exists()
    content = js_path.read_text(encoding="utf-8")
    assert "innerHTML" not in content
    assert "insertAdjacentHTML" not in content
    assert "outerHTML" not in content
    assert "textContent" in content
    assert "document.createElement" in content


@pytest.mark.asyncio
async def test_telegram_memory_conflicts_command() -> None:
    DEFAULT_CONFLICT_INBOX.reset()
    _seed_conflict("cf-tg", tenant_id="default")
    sent: list[str] = []

    async def _send(_cid: str, text: str, **_kw) -> None:
        sent.append(text)

    res = await handle_memory_command("1", "conflicts", send_fn=_send)
    assert res["ok"] is True
    assert res["type"] == "memory_conflicts"
    assert res["open_count"] == 1
    assert res["reply_markup"]["inline_keyboard"]

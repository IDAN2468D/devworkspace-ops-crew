"""Offline tests for Phase 21 (memory_consolidation_service, Alembic 003, MCP, HITL & /memory)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.hitl_service import handlers_phase21 as h21
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import RiskLevel, policy_engine
from services.mcp_server_service import tools_memory as mem_tools
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.memory_consolidation_service import conflict_resolver as cr
from services.memory_consolidation_service import extractor as ext
from services.memory_consolidation_service import store as mem_store
from services.memory_consolidation_service.config import MemoryConsolidationSettings
from services.memory_consolidation_service.main import create_app
from services.notification_service.services.memory_commands import handle_memory_command
from shared import events_topics as et
from shared import schemas_phase21 as s21
from shared.events import KafkaEventBus
from shared.rbac import check_mcp_tool_permission, check_tool_rbac

_MIGRATION_PATH = Path("services/scheduler_service/alembic/versions/003_phase20_documents.py")


class _FakeChromaCollection:
    def __init__(self) -> None:
        self.upserted: list[str] = []
        self.deleted: list[str] = []

    def upsert(self, *, ids: list[str], documents: list[str], metadatas: list[dict[str, Any]]) -> None:
        self.upserted.extend(ids)

    def delete(self, *, ids: list[str]) -> None:
        self.deleted.extend(ids)


def _make_app() -> tuple[TestClient, mem_store.InMemoryMemoryStore, KafkaEventBus, _FakeChromaCollection]:
    col = _FakeChromaCollection()
    adapter = mem_store.ChromaSyncAdapter(client=col)
    store = mem_store.InMemoryMemoryStore(half_life_days=30.0, chroma_sync=adapter)
    bus = KafkaEventBus(service_name="memory-test", enabled=False)
    cfg = MemoryConsolidationSettings(_env_file=None, db_enabled=False, chroma_enabled=False, kafka_enabled=False)
    return TestClient(create_app(cfg=cfg, store=store, bus=bus, chroma_sync=adapter)), store, bus, col


def test_schemas_topics_and_alembic_003_both_tables() -> None:
    for topic in (et.TOPIC_MEMORY_CONSOLIDATED, et.TOPIC_MEMORY_CONFLICT_RESOLVED, et.TOPIC_MEMORY_PURGED):
        assert topic in et.ALL_TOPICS
    src = _MIGRATION_PATH.read_text(encoding="utf-8")
    funcs = {n.name for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)}
    assert {"upgrade", "downgrade"}.issubset(funcs)
    for tok in (
        "ingested_documents",
        "consolidated_memories",
        "ix_consolidated_memories_tenant_cat_key",
        "ix_consolidated_memories_tenant_superseded",
        "superseded_by",
        "decay_score",
    ):
        assert tok in src


def test_extractor_pii_blocking_and_confidence_threshold() -> None:
    bad_samples = [
        "sk-123456789012345678901234",
        "Bearer abcdef1234567890",
        "password=supersecret",
        "050-1234567",
        "ת.ז: 123456789",
        "123-45-6789",
        "user@example.com",
    ]
    for sample in bad_samples:
        assert ext.detect_sensitive_data(sample), f"Expected sensitive block for {sample}"
    ev = {
        "event_type": "ops.run.completed",
        "payload": {
            "facts": [
                {"category": "semantic", "subject_key": "lang", "fact_text": "Prefers Hebrew", "confidence": 0.9},
                {"category": "semantic", "subject_key": "weak", "fact_text": "Maybe blue", "confidence": 0.4},
                {"category": "semantic", "subject_key": "leak", "fact_text": "api_key=xyz123", "confidence": 0.99},
            ]
        },
    }
    accepted, rejected = ext.extract_facts_from_event(ev, tenant_id="t1", min_confidence=0.65)
    assert len(accepted) == 1 and accepted[0].subject_key == "lang" and len(rejected) == 2
    hitl_facts, hitl_rej = ext.extract_facts_from_event(
        {"event_type": "hitl.action.decided", "payload": {"action_type": "gmail_draft", "decision": "approved"}},
        tenant_id="t1",
    )
    assert len(hitl_facts) == 1 and not hitl_rej and hitl_facts[0].category == "preference"


def test_conflict_resolution_and_exponential_decay() -> None:
    now = datetime.now(UTC)
    assert cr.compute_decay_score(now, half_life_days=30.0, now=now) == pytest.approx(1.0)
    assert cr.compute_decay_score(now - timedelta(days=30), half_life_days=30.0, now=now) == pytest.approx(0.5, abs=1e-4)
    assert cr.compute_decay_score(now - timedelta(days=60), half_life_days=30.0, now=now) == pytest.approx(0.25, abs=1e-4)

    old = s21.MemoryFact(id="f1", tenant_id="t1", category="preference", subject_key="editor", fact_text="Uses Vim", created_at=now - timedelta(days=5))
    new = s21.MemoryFact(id="f2", tenant_id="t1", category="preference", subject_key="editor", fact_text="Uses VSCode", created_at=now)
    other = s21.MemoryFact(id="f3", tenant_id="t2", category="preference", subject_key="editor", fact_text="Uses Emacs", created_at=now)
    resolved, resolutions = cr.resolve_conflicts(new, [old, other])
    assert resolved.superseded_by is None and old.superseded_by == "f2" and other.superseded_by is None
    assert len(resolutions) == 1 and resolutions[0].winner_fact_id == "f2"


def test_service_endpoints_tenant_isolation_chroma_and_events() -> None:
    client, _store, bus, col = _make_app()
    h = client.get("/health")
    assert h.status_code == 200 and h.json()["port"] == 8012 and h.json()["min_confidence"] == 0.65

    b1 = s21.MemoryConsolidationBatch(
        tenant_id="t-a",
        events=[{"payload": {"facts": [
            {"category": "preference", "subject_key": "tz", "fact_text": "Timezone is Asia/Jerusalem", "confidence": 0.9},
            {"category": "preference", "subject_key": "bad", "fact_text": "password=oops", "confidence": 0.95},
        ]}}],
    ).model_dump(mode="json")
    r1 = client.post("/api/v1/memory/consolidate", json=b1, headers={"X-Tenant-ID": "t-a"})
    assert r1.status_code == 200 and r1.json()["stored_count"] == 1 and r1.json()["rejected_count"] == 1
    old_id = r1.json()["facts"][0]["id"]
    assert old_id in col.upserted and any(t == et.TOPIC_MEMORY_CONSOLIDATED for t, _ in bus.published_events)

    b2 = s21.MemoryConsolidationBatch(
        tenant_id="t-a",
        events=[{"payload": {"facts": [{"category": "preference", "subject_key": "tz", "fact_text": "Timezone is UTC", "confidence": 0.92}]}}],
    ).model_dump(mode="json")
    r2 = client.post("/api/v1/memory/consolidate", json=b2, headers={"X-Tenant-ID": "t-a"})
    assert r2.status_code == 200 and r2.json()["conflicts_resolved"] == 1
    new_id = r2.json()["facts"][0]["id"]
    assert old_id in col.deleted and any(t == et.TOPIC_MEMORY_CONFLICT_RESOLVED for t, _ in bus.published_events)

    assert client.get("/api/v1/memory/facts", headers={"X-Tenant-ID": "t-a"}).json()["count"] == 1
    assert client.get("/api/v1/memory/facts?include_superseded=true", headers={"X-Tenant-ID": "t-a"}).json()["count"] == 2
    assert client.get("/api/v1/memory/facts", headers={"X-Tenant-ID": "t-b"}).json()["count"] == 0
    srch = client.post("/api/v1/memory/search", json={"query": "UTC", "min_decay_score": 0.5}, headers={"X-Tenant-ID": "t-a"})
    assert srch.status_code == 200 and srch.json()["count"] == 1
    assert client.delete(f"/api/v1/memory/facts/{new_id}", headers={"X-Tenant-ID": "t-b"}).status_code == 404
    deleted = client.delete(f"/api/v1/memory/facts/{new_id}", headers={"X-Tenant-ID": "t-a"})
    assert deleted.status_code == 200 and deleted.json()["status"] == "purged"
    assert any(t == et.TOPIC_MEMORY_PURGED for t, _ in bus.published_events)


@pytest.mark.asyncio
async def test_mcp_42_tools_rbac_hitl_medium_and_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(TOOL_REGISTRY) == 74
    for ro in ("memory_search_consolidated", "memory_list_facts"):
        assert check_tool_role_permission("viewer", ro) and check_mcp_tool_permission("viewer", ro)
    assert not check_tool_role_permission("viewer", "memory_forget_fact") and check_tool_role_permission("developer", "memory_forget_fact")
    ok, reason = check_tool_rbac("developer", "memory_forget_fact", trigger_source="webhook", hitl_approved=False)
    assert not ok and "webhook_requires_hitl" in reason

    mc = mem_tools.InMemoryMemoryConsolidationClient()
    assert (await mem_tools.memory_list_facts(tenant_id="default", client=mc))["count"] == 1
    assert (await mem_tools.memory_list_facts(tenant_id="other", client=mc))["count"] == 0
    assert (await mem_tools.memory_search_consolidated("Hebrew", tenant_id="default", client=mc))["count"] == 1
    with pytest.raises(ValueError):
        await mem_tools.memory_search_consolidated("api_key=leak123", client=mc)
    with pytest.raises(ValueError):
        await mem_tools.memory_forget_fact("../bad", client=mc)
    assert (await mem_tools.memory_forget_fact("mem-sample-001", tenant_id="other", client=mc))["status"] == "not_found"
    assert (await mem_tools.memory_forget_fact("mem-sample-001", tenant_id="default", client=mc))["status"] == "purged"
    assert (await mc.search(s21.MemoryQueryRequest(tenant_id="default", query="")))["count"] == 0
    assert (await mc.forget_fact("missing", s21.MemoryForgetRequest(tenant_id="default")))["status"] == "not_found"

    monkeypatch.setattr("services.hitl_service.handlers_phase21._call_live_memory_forget", lambda *a, **kw: None)
    policy_engine.reload()
    ev = policy_engine.evaluate("memory_forget_fact", auto_approve=True)
    assert ev.risk_level is RiskLevel.MEDIUM and ev.ttl_seconds == 900 and not ev.auto_approve_allowed
    assert "memory_forget_fact" in WRITE_HANDLERS and build_dry_run_preview("memory_forget_fact", {"fact_id": "m1"})["kind"] == "phase21_memory"
    h21.EXECUTED_PHASE21_ACTIONS.clear()
    res = h21.execute_memory_forget_fact({"fact_id": "m1", "tenant_id": "t1"})
    assert res["mode"] == "dry_run" and res["risk_level"] == "MEDIUM" and not res["executed"]

    sent: list[str] = []

    async def _send(cid: str, text: str, reply_markup: Any = None) -> None:
        sent.append(text)

    monkeypatch.delenv("MEMORY_CONSOLIDATION_ENABLED", raising=False)
    assert (await handle_memory_command("1", "list", send_fn=_send))["ok"] is True
    assert (await handle_memory_command("1", "list bogus", send_fn=_send))["error"] == "invalid_category"
    assert (await handle_memory_command("1", "search password=123", send_fn=_send))["error"] == "invalid_query"
    assert (await handle_memory_command("1", "forget mem-1", user_role="viewer", send_fn=_send))["status_code"] == 403
    fgt = await handle_memory_command("1", "forget mem-1", user_role="developer", send_fn=_send)
    assert fgt["ok"] is True and fgt["requires_hitl"] is True and sent

"""Tests for Phase 26 smart-receipt-to-budget-sync (MCP #62)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from services.document_ingestion_service.budget_sync import (
    DEFAULT_BUDGET_STORE,
    ReceiptBudgetSyncStore,
    classify_merchant,
)
from services.document_ingestion_service.config import DocumentIngestionSettings
from services.document_ingestion_service.main import create_app
from services.mcp_server_service.tools_receipt_budget import receipt_budget_sync
from services.mcp_server_service.tools_registry import TOOL_REGISTRY
from services.notification_service.services.budget_commands import handle_budget_command
from shared.events_topics import TOPIC_RECEIPT_BUDGET_SYNCED


def test_idempotent_hebrew_supermarket_categorization() -> None:
    store = ReceiptBudgetSyncStore()
    events: list[dict] = []

    assert classify_merchant("רמי לוי") == "groceries"
    assert classify_merchant("פז") == "fuel"
    assert classify_merchant("Wolt") == "dining"
    assert classify_merchant("KSP") == "tech"

    first = store.sync_receipt(
        doc_sha256="abc123456789", merchant="רמי לוי", total_ils=320.50,
        month="2026-12", raw_ocr_text="Card 4580 1234 5678 9012 total 320.50", event_bus=events,
    )
    assert first["ok"] is True
    assert first["deduplicated"] is False
    assert first["category"] == "groceries"
    assert first["event_published"] is True
    assert events[0]["topic"] == TOPIC_RECEIPT_BUDGET_SYNCED
    assert "4580" not in str(events[0]["payload"])
    assert "CREDIT_CARD" in first["masked_entities"]

    second = store.sync_receipt(
        doc_sha256="abc123456789", merchant="רמי לוי", total_ils=320.50, month="2026-12", event_bus=events,
    )
    assert second["deduplicated"] is True
    assert len(events) == 1
    assert store.summary(month="2026-12").total_ils == 320.50


def test_budget_thresholds_warning_and_exceeded() -> None:
    store = ReceiptBudgetSyncStore()
    r1 = store.sync_receipt(doc_sha256="hash-dining-1", merchant="Aroma cafe", total_ils=820.0, month="2026-12")
    assert r1["category"] == "dining"
    assert r1["alert_status"] == "warning"
    assert r1["utilization_percent"] == 82.0

    r2 = store.sync_receipt(doc_sha256="hash-dining-2", merchant="Aroma cafe", total_ils=230.0, month="2026-12")
    assert r2["alert_status"] == "exceeded"
    assert r2["utilization_percent"] == 105.0

    # Tenant isolation check
    assert store.summary(month="2026-12", tenant_id="other").total_ils == 0.0


def test_budget_summary_endpoint_and_mcp_tool_62() -> None:
    DEFAULT_BUDGET_STORE.reset()
    assert "receipt_budget_sync" in TOOL_REGISTRY

    synced = receipt_budget_sync(
        action="sync", month="2026-12", doc_sha256="mcp-sha-001",
        merchant="שופרסל", total_ils=200.0, role="operator",
    )
    assert synced["ok"] is True
    assert synced["category"] == "groceries"

    summary = receipt_budget_sync(action="summary", month="2026-12")
    assert summary["ok"] is True
    assert summary["month"] == "2026-12"
    assert summary["total_ils"] == 200.0
    assert "categories" in summary
    assert "alerts" in summary

    cfg = DocumentIngestionSettings(kafka_enabled=False, db_enabled=False)
    client = TestClient(create_app(cfg=cfg))
    resp = client.get("/documents/budget/summary", params={"month": "2026-12"})
    assert resp.status_code == 200
    assert resp.json()["total_ils"] == 200.0


@pytest.mark.asyncio
async def test_telegram_budget_command() -> None:
    DEFAULT_BUDGET_STORE.reset()
    sent: list[str] = []

    async def _send(_cid: str, text: str, **_kw) -> None:
        sent.append(text)

    bad = await handle_budget_command("1", "bad-month", send_fn=_send)
    assert bad["ok"] is False
    assert bad["status_code"] == 422

    ok = await handle_budget_command("1", "2026-12", send_fn=_send)
    assert ok["ok"] is True
    assert "2026-12" in sent[-1]

"""Phase 23.5 regression tests: live SQL persistence, URL encoding, K8s overlays & 0 warnings."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text

from services.document_ingestion_service.store import PostgresDocumentStore
from services.israel_lifeops_service.config import IsraelLifeOpsSettings
from services.israel_lifeops_service.packages_il import track_package
from services.memory_consolidation_service.store import ChromaSyncAdapter, PostgresMemoryStore
from shared.schemas_phase20 import DocumentIngestionRecord, DocumentQueryRequest
from shared.schemas_phase21 import MemoryFact, MemoryQueryRequest
from shared.schemas_phase23 import ILPackageTrackRequest

REPO_ROOT = Path(__file__).resolve().parents[1]

_CREATE_DOC_TABLE = """
CREATE TABLE ingested_documents (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, filename TEXT NOT NULL,
    content_type TEXT NOT NULL, doc_type TEXT NOT NULL, sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL, extracted_text TEXT NOT NULL,
    structured_json TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (tenant_id, sha256)
)
"""

_CREATE_MEM_TABLE = """
CREATE TABLE consolidated_memories (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, category TEXT NOT NULL,
    subject_key TEXT NOT NULL, fact_text TEXT NOT NULL, confidence REAL NOT NULL,
    decay_score REAL NOT NULL, superseded_by TEXT, source_ref TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
)
"""


def _init_db(db_path: Path, ddl: str) -> str:
    url = f"sqlite:///{db_path.as_posix()}"
    from sqlalchemy import create_engine

    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(ddl))
    engine.dispose()
    return url


def test_postgres_document_store_roundtrip_and_summary(tmp_path: Path) -> None:
    db_url = _init_db(tmp_path / "docs.sqlite", _CREATE_DOC_TABLE)
    writer = PostgresDocumentStore(db_url, enabled=True)
    assert writer.backend == "postgres"
    rec1 = DocumentIngestionRecord(
        doc_id="doc_1", tenant_id="acme", filename="receipt_a.pdf",
        content_type="application/pdf", extension="pdf", doc_type="receipt",
        sha256="a" * 64, size_bytes=1234, extracted_text="SuperPharm total 100.00",
        structured_json={"vendor": "SuperPharm", "total": 100.0, "vat_amount": 17.0, "currency": "ILS"},
        created_at=datetime(2026, 12, 21, 9, 0, tzinfo=UTC),
    )
    rec2 = DocumentIngestionRecord(
        doc_id="doc_2", tenant_id="other", filename="receipt_b.pdf",
        content_type="application/pdf", extension="pdf", doc_type="receipt",
        sha256="b" * 64, size_bytes=456, extracted_text="OtherTenant total 999.00",
        structured_json={"vendor": "OtherCo", "total": 999.0, "vat_amount": 170.0, "currency": "ILS"},
    )
    _, dup1 = writer.save(rec1)
    assert dup1 is False
    writer.save(rec2)

    # Fresh store instance simulates service restart with empty in-memory cache
    restarted = PostgresDocumentStore(db_url, enabled=True)
    assert restarted.get("doc_1", "acme") is not None
    assert restarted.get("doc_1", "other") is None
    assert restarted.get_by_sha256("acme", "a" * 64) is not None
    _, dup_after_restart = restarted.save(rec1.model_copy(update={"doc_id": "doc_dup"}))
    assert dup_after_restart is True

    queried = restarted.query(DocumentQueryRequest(
        tenant_id="acme", doc_type="receipt", vendor="super",
        search_text="superpharm", min_total=50.0, max_total=150.0, limit=10,
    ))
    assert [d.doc_id for d in queried] == ["doc_1"]
    summary = restarted.receipt_summary("acme")
    assert summary["count"] == 1
    assert summary["total_amount"] == 100.0
    assert summary["total_vat"] == 17.0
    assert summary["by_vendor"] == {"SuperPharm": 100.0}

    writer._engine.dispose()
    restarted._engine.dispose()


def test_postgres_document_store_offline_fallback() -> None:
    offline = PostgresDocumentStore("", enabled=False)
    assert offline.backend == "in_memory"
    rec = DocumentIngestionRecord(
        doc_id="doc_off", tenant_id="t1", filename="c.pdf",
        content_type="application/pdf", extension="pdf", doc_type="contract",
        sha256="c" * 64, size_bytes=10, extracted_text="clause 1",
    )
    offline.save(rec)
    assert offline.get("doc_off", "t1") is not None


def test_postgres_memory_store_persistence_isolation_conflict_delete(tmp_path: Path) -> None:
    db_url = _init_db(tmp_path / "mem.sqlite", _CREATE_MEM_TABLE)
    chroma1 = MagicMock()
    chroma2 = MagicMock()
    writer = PostgresMemoryStore(db_url, enabled=True, chroma_sync=ChromaSyncAdapter(client=chroma1))
    assert writer.backend == "postgres"
    f1 = MemoryFact(
        id="mem_1", tenant_id="acme", category="preference", subject_key="deploy_day",
        fact_text="Deploy on Tuesday", confidence=0.9,
        created_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
    )
    f_other = MemoryFact(
        id="mem_other", tenant_id="other", category="preference", subject_key="deploy_day",
        fact_text="Other tenant deploy Friday", confidence=0.9,
    )
    writer.upsert_fact(f1)
    writer.upsert_fact(f_other)
    chroma1.upsert.assert_called()

    # Restarted instance resolves conflicts against persisted DB row and isolates tenants
    restarted = PostgresMemoryStore(db_url, enabled=True, chroma_sync=ChromaSyncAdapter(client=chroma2))
    assert restarted.get("mem_1", "acme") is not None
    assert restarted.get("mem_1", "other") is None
    f2 = MemoryFact(
        id="mem_2", tenant_id="acme", category="preference", subject_key="deploy_day",
        fact_text="Deploy on Wednesday", confidence=0.95,
        created_at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
    )
    _, resolutions = restarted.upsert_fact(f2)
    assert len(resolutions) == 1
    assert resolutions[0].superseded_fact_id == "mem_1"
    assert resolutions[0].winner_fact_id == "mem_2"
    chroma2.delete.assert_any_call(ids=["mem_1"])

    active = restarted.list_facts("acme", include_superseded=False)
    assert [f.id for f in active] == ["mem_2"]
    hits = restarted.search(MemoryQueryRequest(tenant_id="acme", query="Wednesday", limit=5))
    assert [f.id for f in hits] == ["mem_2"]
    assert restarted.delete("mem_2", "other") is None
    removed = restarted.delete("mem_2", "acme")
    assert removed is not None and removed.id == "mem_2"
    chroma2.delete.assert_any_call(ids=["mem_2"])

    third = PostgresMemoryStore(db_url, enabled=True)
    assert third.get("mem_2", "acme") is None
    assert third.get("mem_other", "other") is not None

    writer._engine.dispose()
    restarted._engine.dispose()
    third._engine.dispose()


@pytest.mark.parametrize("bad_code", ["../../admin/secret", "RR123/456 IL", "CH 1/2?x=1#frag"])
def test_packages_il_url_encodes_tracking_number(bad_code: str) -> None:
    cfg = IsraelLifeOpsSettings(
        il_lifeops_offline_fallback=False,
        il_packages_api_url="https://api.example.test/v1",
        il_packages_api_key="dummy-key",
    )
    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = {"tracking_number": bad_code, "carrier": "israel_post", "status": "in_transit"}
    with patch("services.israel_lifeops_service.packages_il.httpx.get", return_value=fake_resp) as mock_get:
        result = track_package(ILPackageTrackRequest(tracking_number=bad_code), cfg)
    assert result["mode"] == "live_packages"
    called_url = mock_get.call_args.args[0]
    assert called_url.startswith("https://api.example.test/v1/track/")
    tail = called_url.split("/track/", 1)[1]
    assert "/" not in tail
    assert "?" not in tail
    assert "#" not in tail
    assert ".." not in tail or "%2F" in tail


def test_k8s_overlays_include_phase19_23_services() -> None:
    expected = [
        "webhook-ingestion-service",
        "document-ingestion-service",
        "memory-consolidation-service",
        "israel-lifeops-service",
    ]
    local_kustomize = (REPO_ROOT / "infra/k8s/overlays/local/kustomization.yaml").read_text(encoding="utf-8")
    local_patch = (REPO_ROOT / "infra/k8s/overlays/local/patch-local.yaml").read_text(encoding="utf-8")
    prod_netpol = (REPO_ROOT / "infra/k8s/overlays/prod/network-policy.yaml").read_text(encoding="utf-8")
    for svc in expected:
        assert f"devworkspace-{svc.replace('-', '_')}" in local_kustomize
        assert f"name: {svc}" in local_patch
        assert f"app: {svc}" in prod_netpol

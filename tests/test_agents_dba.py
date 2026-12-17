"""Offline tests for Phase 14 DatabaseAndMigrationGuardianAgent."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.ops_agent_service.agents_dba import (
    analyze_query_plan_readonly,
    audit_migration_safety,
    build_dba_guardian_agent,
)
from services.ops_agent_service.mcp_connectors import MCPToolBundle


def test_audit_migration_safety_safe_migration_is_low_risk() -> None:
    safe_sql = """
    ALTER TABLE users ADD COLUMN nickname TEXT DEFAULT '';
    CREATE INDEX CONCURRENTLY idx_users_nickname ON users (nickname);
    """
    res = audit_migration_safety(safe_sql, migration_name="001_safe_add")
    assert res["risk_level"] == "low"
    assert res["findings"] == []
    assert res["hitl"] is None


def test_audit_migration_safety_detects_critical_drop_table_and_queues_hitl() -> None:
    risky_sql = "DROP TABLE legacy_audit_logs;"
    res = audit_migration_safety(risky_sql, migration_name="002_drop_legacy")
    assert res["risk_level"] == "critical"
    assert any(f["rule"] == "drop_table" for f in res["findings"])
    assert res["hitl"] is not None
    assert res["hitl"]["status"] == "pending_hitl"
    assert res["hitl"]["action_type"] == "dba_migration_review_issue"


def test_audit_migration_safety_detects_all_locking_hazards() -> None:
    alembic_py = """
    def upgrade():
        op.drop_column("orders", "legacy_code")
        op.alter_column("orders", "amount", type_=sa.Numeric(12, 2))
        op.create_index("idx_orders_created", "orders", ["created_at"])
        op.add_column("orders", sa.Column("tenant_id", sa.String(), nullable=False))
    """
    res = audit_migration_safety(alembic_py, migration_name="003_alembic_locks")
    rules = {f["rule"] for f in res["findings"]}
    assert res["risk_level"] == "high"
    assert {"drop_column", "alter_column_type", "non_concurrent_index", "not_null_without_default"} <= rules
    assert res["hitl"] is not None
    assert res["hitl"]["action_type"] == "dba_migration_review_issue"


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DELETE FROM users WHERE id = 1",
        "UPDATE users SET role = 'admin'",
        "INSERT INTO users (name) VALUES ('x')",
        "DROP TABLE users",
        "ALTER TABLE users ADD COLUMN x INT",
        "TRUNCATE TABLE audit_logs",
        "SELECT * FROM users; DROP TABLE users",
        "EXPLAIN ANALYZE DELETE FROM users",
        "",
    ],
)
def test_analyze_query_plan_readonly_blocks_mutating_and_multi_stmt_sql(bad_sql: str) -> None:
    res = analyze_query_plan_readonly(bad_sql)
    assert res["allowed"] is False
    assert res["mode"] == "blocked_by_readonly_guard"
    assert res["error"]


def test_analyze_query_plan_readonly_enforces_limit_and_fallback_heuristics() -> None:
    res_no_limit = analyze_query_plan_readonly("SELECT * FROM events", limit=25)
    assert res_no_limit["allowed"] is True
    assert res_no_limit["mode"] == "in_memory_fallback"
    assert res_no_limit["enforced_sql"].endswith("LIMIT 25")
    assert res_no_limit["estimated_scan"] == "Seq Scan"
    assert len(res_no_limit["plan_warnings"]) >= 2

    res_clamped = analyze_query_plan_readonly("SELECT id FROM events WHERE id = 1 LIMIT 999;", limit=50)
    assert res_clamped["allowed"] is True
    assert "LIMIT 50" in res_clamped["enforced_sql"]
    assert res_clamped["estimated_scan"] == "Index Scan"
    assert res_clamped["plan_warnings"] == []


def test_build_dba_guardian_agent_wires_postgres_tool_when_present() -> None:
    bundle = MCPToolBundle()
    agent = build_dba_guardian_agent(None, bundle)
    assert agent.name == "DatabaseAndMigrationGuardianAgent"
    assert len(agent.tools) == 3

    fake_pg = SimpleNamespace(name="postgres_mcp")
    bundle.postgres = fake_pg
    pg_agent = build_dba_guardian_agent(None, bundle)
    assert fake_pg in pg_agent.tools

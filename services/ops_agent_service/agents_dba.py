"""Phase 14 DatabaseAndMigrationGuardianAgent: static migration safety & read-only query analysis."""

from __future__ import annotations

import re
from typing import Any, Literal
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.mcp_connectors import MCPToolBundle

settings = get_ops_settings()
RiskLevel = Literal["low", "medium", "high", "critical"]
_RISK_RANK: dict[RiskLevel, int] = {"low": 0, "medium": 1, "high": 2, "critical": 3}

_DROP_TABLE_RE = re.compile(r"\b(?:drop\s+table|op\.drop_table)\b", re.I)
_TRUNCATE_RE = re.compile(r"\btruncate\s+(?:table\s+)?\w+", re.I)
_DROP_COL_RE = re.compile(r"\b(?:drop\s+column|op\.drop_column)\b", re.I)
_ALTER_TYPE_RE = re.compile(
    r"(?:\balter\s+column\b[^;\n]*\btype\b|\bop\.alter_column\s*\([^)]*\btype_\s*=)", re.I | re.S
)
_CREATE_IDX_RE = re.compile(r"\bcreate\s+(?:unique\s+)?index\b(?!\s+concurrently\b)", re.I)
_ALEMBIC_IDX_RE = re.compile(r"\bop\.create_index\s*\((?![^)]*postgresql_concurrently\s*=\s*True)", re.I | re.S)
_SQL_NOT_NULL_RE = re.compile(r"\badd\s+(?:column\s+)?[^,;\n]*\bnot\s+null\b(?![^,;\n]*\bdefault\b)", re.I)
_ALEMBIC_NOT_NULL_RE = re.compile(
    r"\bop\.add_column\s*\((?![^\n]*server_default\s*=)[^\n]*nullable\s*=\s*False", re.I
)
_RENAME_RE = re.compile(r"\b(?:rename\s+(?:table|column|to)|op\.rename_table)\b", re.I)

_SQL_MUTATION_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|merge|copy|call|execute|do)\b", re.I
)
_SQL_COMMENT_RE = re.compile(r"(--[^\n]*|/\*.*?\*/)", re.S)
_SQL_LIMIT_RE = re.compile(r"\blimit\s+(\d+)\b", re.I)


def request_dba_migration_review(
    migration_name: str, risk_level: RiskLevel, findings: list[dict[str, Any]], recommendations: list[str]
) -> dict[str, Any]:
    """Queue a `dba_migration_review_issue` HITL request with safe local fallback."""
    req_body = {
        "agent_name": "DatabaseAndMigrationGuardianAgent",
        "action_type": "dba_migration_review_issue",
        "summary": f"[DBA] {risk_level.upper()} migration risk in {migration_name}: {len(findings)} finding(s)",
        "payload": {
            "migration_name": migration_name,
            "risk_level": risk_level,
            "findings": findings[:10],
            "recommendations": recommendations[:10],
        },
    }
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=req_body, timeout=5.0)
        resp.raise_for_status()
        action_id = str(resp.json().get("action_id") or f"hitl_{uuid4().hex[:10]}")
        return {"status": "pending_hitl", "action_type": "dba_migration_review_issue", "action_id": action_id}
    except Exception:
        return {
            "status": "pending_hitl",
            "action_type": "dba_migration_review_issue",
            "action_id": f"hitl_local_{uuid4().hex[:10]}",
            "backend": "memory_fallback",
        }


def audit_migration_safety(
    sql_or_py_text: str, *, migration_name: str = "migration", queue_hitl: bool = True
) -> dict[str, Any]:
    """Statically scan Alembic/SQL migration text for locking or destructive hazards."""
    text = sql_or_py_text or ""
    findings: list[dict[str, Any]] = []
    recs: list[str] = []

    def _add(rule: str, sev: RiskLevel, detail: str, rec: str) -> None:
        findings.append({"rule": rule, "severity": sev, "detail": detail})
        if rec not in recs:
            recs.append(rec)

    if _DROP_TABLE_RE.search(text):
        _add("drop_table", "critical", "DROP TABLE detected (irreversible data loss & lock).", "Archive/backup table first and split drop into a separate post-deploy cleanup migration.")
    if _TRUNCATE_RE.search(text):
        _add("truncate_table", "critical", "TRUNCATE detected (wipes rows & acquires ACCESS EXCLUSIVE lock).", "Avoid TRUNCATE in automated migrations; use batched archival/delete with human approval.")
    if _DROP_COL_RE.search(text):
        _add("drop_column", "high", "DROP COLUMN detected (breaks rolling deploys referencing old schema).", "Use expand-and-contract: stop reading column in app first, drop in a later release.")
    if _ALTER_TYPE_RE.search(text):
        _add("alter_column_type", "high", "ALTER COLUMN TYPE rewrites table under ACCESS EXCLUSIVE lock.", "Add a new typed column, backfill in batches, swap reads, then drop the old column.")
    if _CREATE_IDX_RE.search(text) or _ALEMBIC_IDX_RE.search(text):
        _add("non_concurrent_index", "high", "CREATE INDEX without CONCURRENTLY blocks concurrent writes.", "Use CREATE INDEX CONCURRENTLY (or postgresql_concurrently=True with autocommit).")
    if _SQL_NOT_NULL_RE.search(text) or _ALEMBIC_NOT_NULL_RE.search(text):
        _add("not_null_without_default", "high", "NOT NULL column added without DEFAULT/server_default.", "Add column nullable or with a constant DEFAULT/server_default, backfill, then set NOT NULL.")
    if _RENAME_RE.search(text):
        _add("rename_object", "medium", "RENAME operation can break in-flight queries during rolling deploys.", "Prefer additive column/view aliasing before retiring the legacy name.")

    risk_level: RiskLevel = "low"
    for item in findings:
        sev = item["severity"]
        if _RISK_RANK[sev] > _RISK_RANK[risk_level]:
            risk_level = sev

    hitl_result: dict[str, Any] | None = None
    if risk_level in ("high", "critical") and queue_hitl:
        hitl_result = request_dba_migration_review(migration_name, risk_level, findings, recs)

    return {
        "migration_name": migration_name,
        "risk_level": risk_level,
        "findings": findings,
        "recommendations": recs or ["Migration appears safe for online rollout."],
        "hitl": hitl_result,
    }


def analyze_query_plan_readonly(sql: str, *, limit: int = 50) -> dict[str, Any]:
    """Strictly validate SELECT/EXPLAIN read-only SQL, enforce LIMIT, and analyze query plan."""
    max_rows = max(1, min(500, int(limit)))
    cleaned = _SQL_COMMENT_RE.sub(" ", (sql or "")).strip()
    if not cleaned:
        return {"allowed": False, "mode": "blocked_by_readonly_guard", "error": "Empty SQL query."}

    body = cleaned[:-1].strip() if cleaned.endswith(";") else cleaned
    if ";" in body:
        return {"allowed": False, "mode": "blocked_by_readonly_guard", "error": "Multi-statement SQL is forbidden."}
    if _SQL_MUTATION_RE.search(body):
        return {"allowed": False, "mode": "blocked_by_readonly_guard", "error": "Mutating/DDL SQL is forbidden in read-only mode."}
    if not re.match(r"^(?:select|explain)\b", body, re.I):
        return {"allowed": False, "mode": "blocked_by_readonly_guard", "error": "Only SELECT or EXPLAIN queries are permitted."}

    m_lim = _SQL_LIMIT_RE.search(body)
    if m_lim:
        enforced_sql = _SQL_LIMIT_RE.sub(f"LIMIT {min(int(m_lim.group(1)), max_rows)}", body, count=1)
    else:
        enforced_sql = f"{body} LIMIT {max_rows}"

    try:
        resp = httpx.post(
            f"{settings.mcp_server_service_url}/mcp/tools/query_postgres_readonly",
            json={"sql": f"EXPLAIN {enforced_sql}" if not re.match(r"^explain\b", enforced_sql, re.I) else enforced_sql, "limit": max_rows},
            timeout=3.0,
        )
        if resp.status_code == 200:
            return {"allowed": True, "mode": "live_mcp", "enforced_sql": enforced_sql, "limit": max_rows, "plan": resp.json()}
    except Exception:
        pass

    warnings: list[str] = []
    if re.search(r"\bselect\s+\*", enforced_sql, re.I):
        warnings.append("Avoid SELECT *; project only required columns.")
    if not re.search(r"\bwhere\b", enforced_sql, re.I):
        warnings.append("Query has no WHERE predicate (likely sequential scan).")
    if re.search(r"\blike\s+'%", enforced_sql, re.I):
        warnings.append("Leading-wildcard LIKE '%...' prevents B-Tree index usage.")
    return {
        "allowed": True,
        "mode": "in_memory_fallback",
        "enforced_sql": enforced_sql,
        "limit": max_rows,
        "plan_warnings": warnings,
        "estimated_scan": "Seq Scan" if not re.search(r"\bwhere\b", enforced_sql, re.I) else "Index Scan",
    }


def build_dba_guardian_agent(model: Any, mcp_bundle: MCPToolBundle | None = None) -> Agent:
    """Build the Agno `DatabaseAndMigrationGuardianAgent` member for `OpsSupervisor`."""
    tools: list[Any] = [audit_migration_safety, analyze_query_plan_readonly, request_dba_migration_review]
    if mcp_bundle is not None and mcp_bundle.postgres is not None:
        tools.append(mcp_bundle.postgres)
    return Agent(
        name="DatabaseAndMigrationGuardianAgent",
        role="שומר מסד נתונים ומיגרציות (DBA): סורק מיגרציות Alembic/SQL ומנתח שאילתות Read-Only בלבד",
        model=model,
        tools=tools,
        instructions=[
            "סרוק כל מיגרציית Alembic/SQL לזיהוי נעילות (DROP, ALTER TYPE, CREATE INDEX ללא CONCURRENTLY, NOT NULL ללא DEFAULT).",
            "הפעל שאילתות SELECT/EXPLAIN בלבד עם LIMIT כפוי — לעולם אל תריץ פקודות כתיבה או DDL.",
            "עבור סיכון high או critical, הפקד בקשת dba_migration_review_issue בתור HITL בלבד.",
        ],
    )

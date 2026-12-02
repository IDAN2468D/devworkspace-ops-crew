import asyncio
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import create_engine, text

from services.mcp_server_service.config import get_mcp_server_settings
from services.mcp_server_service.tools_ops import enqueue_hitl_action

settings = get_mcp_server_settings()

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|EXEC|ATTACH|PRAGMA)\b",
    re.I,
)
_LIMIT_RE = re.compile(r"\bLIMIT\s+\d+\b", re.I)


def validate_readonly_sql(sql: str, max_limit: int = 50) -> str:
    """Validate that SQL is a single read-only SELECT statement and enforce a LIMIT."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL query cannot be empty")
    if ";" in cleaned or "--" in cleaned or "/*" in cleaned:
        raise ValueError("Multi-statement SQL or comments are forbidden")
    if not cleaned.upper().startswith("SELECT "):
        raise ValueError("Only SELECT read-only queries are permitted")
    if _FORBIDDEN_SQL_RE.search(cleaned):
        raise ValueError("SQL contains forbidden write or DDL keyword")
    if not _LIMIT_RE.search(cleaned):
        cleaned = f"{cleaned} LIMIT {max_limit}"
    return cleaned


def db_readonly_query(sql: str, max_limit: int = 50) -> dict[str, Any]:
    """Execute a validated read-only SELECT query with enforced LIMIT and 3s timeout."""
    safe_sql = validate_readonly_sql(sql, max_limit=min(max(1, max_limit), 100))
    connect_args: dict[str, Any] = {}
    if settings.database_url.startswith("sqlite"):
        connect_args["timeout"] = 3
    elif "postgresql" in settings.database_url:
        connect_args["options"] = "-c statement_timeout=3000"

    engine = create_engine(settings.database_url, future=True, connect_args=connect_args)
    try:
        with engine.connect() as conn:
            result = conn.execute(text(safe_sql))
            columns = list(result.keys())
            rows = [dict(zip(columns, row, strict=False)) for row in result.fetchmany(max_limit)]
        return {"ok": True, "sql": safe_sql, "row_count": len(rows), "rows": rows}
    finally:
        engine.dispose()


async def jira_query_or_create(
    action: str,
    jql: str = "ORDER BY updated DESC",
    issue_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Query Jira issues directly (read-only) or enqueue Jira creation via HITL."""
    act = action.strip().lower()
    if act == "create":
        payload = issue_payload or {}
        summary = str(payload.get("summary") or "New Jira task from MCP")
        return await enqueue_hitl_action(
            action_type="jira_create",
            payload=payload,
            reason=f"יצירת משימת Jira חדשה: {summary}",
            agent_name="JiraMCPTool",
        )
    if act != "query":
        raise ValueError("Unsupported Jira action; expected 'query' or 'create'")

    if settings.jira_base_url and settings.jira_email and settings.jira_api_token:
        url = f"{settings.jira_base_url.rstrip('/')}/rest/api/3/search"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, params={"jql": jql, "maxResults": 10}, auth=(settings.jira_email, settings.jira_api_token))
            resp.raise_for_status()
            data = resp.json()
            return {"mode": "live", "total": data.get("total", 0), "issues": data.get("issues", [])}

    return {
        "mode": "dry_run",
        "jql": jql,
        "issues": [
            {"key": "OPS-101", "summary": "Harden Agent Guardrails & Evals CI Gate", "status": "In Progress"},
            {"key": "OPS-102", "summary": "Deploy Custom MCP Server to Kubernetes", "status": "To Do"},
        ],
    }


def run_targeted_tests(test_path: str = "tests/test_hitl.py") -> dict[str, Any]:
    """Run pytest restricted strictly to the tests/ directory with a 30s timeout."""
    normalized = test_path.replace("\\", "/").strip()
    if not normalized.startswith("tests/") or ".." in normalized:
        raise ValueError("test_path must stay inside 'tests/' without '..' traversal")
    if not Path(normalized).exists():
        raise FileNotFoundError(f"Test target '{normalized}' not found")

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", normalized, "-q", "--tb=short"],
        capture_output=True, text=True, timeout=30, check=False,
    )
    tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-8:]
    return {"ok": proc.returncode == 0, "exit_code": proc.returncode, "test_path": normalized, "summary": "\n".join(tail)}


async def index_spec_document(
    doc_id: str,
    title: str,
    content: str,
    project: str = "general",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Index or update a SPEC document in rag-service."""
    if not doc_id.strip() or not title.strip() or len(content.strip()) < 10:
        raise ValueError("doc_id, title, and content (min 10 chars) are required")
    rag_base = getattr(settings, "rag_service_url", "http://rag-service:8003").rstrip("/")
    body = {"doc_id": doc_id.strip(), "title": title.strip(), "content": content, "project": project, "tenant_id": tenant_id}
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(f"{rag_base}/api/v1/rag/ingest", json=body, headers={"X-Tenant-ID": tenant_id})
        resp.raise_for_status()
        return resp.json()


async def run_evals_suite(mode: str = "deterministic") -> dict[str, Any]:
    """Run the deterministic agent evals suite off the event loop and return a JSON summary."""
    resolved_mode = mode.strip().lower()
    if resolved_mode != "deterministic":
        raise ValueError("Only 'deterministic' evals mode is supported via MCP")
    from evals.runner import run_evals

    summary = await asyncio.to_thread(run_evals, mode="deterministic")
    return {
        "mode": summary.get("mode", resolved_mode),
        "total_cases": summary.get("total_cases", 0),
        "duration_seconds": summary.get("duration_seconds", 0.0),
        "metrics": summary.get("metrics", {}),
        "gate_passed": summary.get("gate_passed", False),
        "failures": summary.get("failures", []),
    }

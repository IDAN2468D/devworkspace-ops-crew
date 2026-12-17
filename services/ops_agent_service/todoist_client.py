"""Direct Read-Only Todoist API v1 client replacing deprecated REST v2 MCP server."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from services.ops_agent_service.guardrails import wrap_untrusted_data
from services.ops_agent_service.output_budget import budget_tool_output

TODOIST_API_V1_BASE = "https://api.todoist.com/api/v1"


def _todoist_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


def _compact_task(task: dict[str, Any]) -> dict[str, Any]:
    due = task.get("due") or {}
    return {
        "id": task.get("id", ""),
        "content": task.get("content", ""),
        "description": (task.get("description") or "")[:240],
        "priority": task.get("priority", 1),
        "due": due.get("string") or due.get("date") if isinstance(due, dict) else due,
        "labels": task.get("labels", []),
        "project_id": task.get("project_id", ""),
    }


@budget_tool_output()
def todoist_get_tasks(filter_str: str = "", limit: int = 30) -> str:
    """Read active tasks from Todoist API v1 (Read-Only). Supports optional filter like 'today' or 'overdue'."""
    token = os.getenv("TODOIST_API_TOKEN", "").strip()
    safe_limit = max(1, min(int(limit), 100))
    if not token:
        return json.dumps({"mode": "unconfigured", "tasks": [], "error": "TODOIST_API_TOKEN is not set"}, ensure_ascii=False)
    try:
        if filter_str.strip():
            url = f"{TODOIST_API_V1_BASE}/tasks/filter"
            params: dict[str, Any] = {"query": filter_str.strip(), "limit": safe_limit}
        else:
            url = f"{TODOIST_API_V1_BASE}/tasks"
            params = {"limit": safe_limit}
        resp = httpx.get(url, headers=_todoist_headers(token), params=params, timeout=10.0)
        resp.raise_for_status()
        payload = resp.json()
        raw_items = payload.get("results", payload) if isinstance(payload, dict) else payload
        tasks = [_compact_task(item) for item in (raw_items or [])[:safe_limit] if isinstance(item, dict)]
        raw = json.dumps(
            {"mode": "live_api_v1", "filter": filter_str, "count": len(tasks), "tasks": tasks},
            ensure_ascii=False,
        )
        return wrap_untrusted_data(raw, source="todoist")
    except Exception as exc:
        return json.dumps({"mode": "error", "filter": filter_str, "tasks": [], "error": str(exc)}, ensure_ascii=False)


@budget_tool_output()
def todoist_get_projects(limit: int = 30) -> str:
    """Read projects from Todoist API v1 (Read-Only)."""
    token = os.getenv("TODOIST_API_TOKEN", "").strip()
    safe_limit = max(1, min(int(limit), 100))
    if not token:
        return json.dumps({"mode": "unconfigured", "projects": [], "error": "TODOIST_API_TOKEN is not set"}, ensure_ascii=False)
    try:
        resp = httpx.get(
            f"{TODOIST_API_V1_BASE}/projects",
            headers=_todoist_headers(token),
            params={"limit": safe_limit},
            timeout=10.0,
        )
        resp.raise_for_status()
        payload = resp.json()
        raw_items = payload.get("results", payload) if isinstance(payload, dict) else payload
        projects = [
            {"id": p.get("id", ""), "name": p.get("name", ""), "color": p.get("color", "")}
            for p in (raw_items or [])[:safe_limit]
            if isinstance(p, dict)
        ]
        raw = json.dumps({"mode": "live_api_v1", "count": len(projects), "projects": projects}, ensure_ascii=False)
        return wrap_untrusted_data(raw, source="todoist")
    except Exception as exc:
        return json.dumps({"mode": "error", "projects": [], "error": str(exc)}, ensure_ascii=False)


def build_todoist_v1_toolkit() -> Any:
    """Return an Agno Toolkit exposing Read-Only Todoist API v1 tools."""
    try:
        from agno.tools import Toolkit

        return Toolkit(name="todoist_api_v1", tools=[todoist_get_tasks, todoist_get_projects])
    except Exception:
        return todoist_get_tasks

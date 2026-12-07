"""Read-Only Jira Cloud MCP stdio server exposing list_projects, search_issues, and get_issue."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
from fastmcp import FastMCP

mcp = FastMCP("jira-cloud")


def _jira_config() -> tuple[str, tuple[str, str]]:
    base = os.getenv("JIRA_URL", "").strip().rstrip("/")
    email = os.getenv("JIRA_EMAIL", "").strip()
    token = os.getenv("JIRA_API_TOKEN", "").strip()
    if not (base and email and token):
        raise RuntimeError("JIRA_URL, JIRA_EMAIL, and JIRA_API_TOKEN must be configured")
    return base, (email, token)


def _req(method: str, path: str, *, json_body: dict[str, Any] | None = None, params: dict[str, Any] | None = None) -> Any:
    base, auth = _jira_config()
    with httpx.Client(timeout=12.0, auth=auth, headers={"Accept": "application/json"}) as client:
        resp = client.request(method, f"{base}{path}", json=json_body, params=params)
        resp.raise_for_status()
        return resp.json()


def _extract_adf_text(node: Any) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        parts = [node["text"]] if "text" in node else []
        for child in node.get("content") or []:
            parts.append(_extract_adf_text(child))
        return " ".join(p for p in parts if p).strip()
    if isinstance(node, list):
        return " ".join(_extract_adf_text(item) for item in node).strip()
    return ""


@mcp.tool()
def list_projects(max_results: int = 20) -> str:
    """List Jira projects visible to the authenticated user."""
    data = _req("GET", "/rest/api/3/project/search", params={"maxResults": max(1, min(max_results, 50))})
    base, _ = _jira_config()
    projects = [
        {
            "key": p.get("key"),
            "name": p.get("name"),
            "project_type": p.get("projectTypeKey"),
            "url": f"{base}/browse/{p.get('key')}",
        }
        for p in data.get("values") or []
    ]
    return json.dumps({"source": "jira_live", "count": len(projects), "projects": projects}, ensure_ascii=False)


@mcp.tool()
def search_issues(jql: str = "ORDER BY updated DESC", max_results: int = 10) -> str:
    """Search Jira issues using JQL (Read-Only)."""
    clean_jql = (jql or "ORDER BY updated DESC").strip()
    body = {
        "jql": clean_jql,
        "maxResults": max(1, min(max_results, 25)),
        "fields": ["summary", "status", "priority", "assignee", "issuetype", "updated", "project"],
    }
    data = _req("POST", "/rest/api/3/search/jql", json_body=body)
    base, _ = _jira_config()
    issues = []
    for item in data.get("issues") or []:
        f = item.get("fields") or {}
        key = item.get("key")
        issues.append(
            {
                "key": key,
                "summary": f.get("summary"),
                "status": (f.get("status") or {}).get("name"),
                "priority": (f.get("priority") or {}).get("name"),
                "type": (f.get("issuetype") or {}).get("name"),
                "assignee": (f.get("assignee") or {}).get("displayName"),
                "project": (f.get("project") or {}).get("key"),
                "updated": f.get("updated"),
                "url": f"{base}/browse/{key}",
            }
        )
    return json.dumps({"source": "jira_live", "jql": clean_jql, "count": len(issues), "issues": issues}, ensure_ascii=False)


@mcp.tool()
def get_issue(issue_key: str) -> str:
    """Get detailed information for a specific Jira issue key (e.g. SMS-1)."""
    key = issue_key.strip().upper()
    data = _req("GET", f"/rest/api/3/issue/{key}")
    base, _ = _jira_config()
    f = data.get("fields") or {}
    payload = {
        "source": "jira_live",
        "key": data.get("key"),
        "summary": f.get("summary"),
        "description": _extract_adf_text(f.get("description"))[:1500],
        "status": (f.get("status") or {}).get("name"),
        "priority": (f.get("priority") or {}).get("name"),
        "type": (f.get("issuetype") or {}).get("name"),
        "assignee": (f.get("assignee") or {}).get("displayName"),
        "reporter": (f.get("reporter") or {}).get("displayName"),
        "created": f.get("created"),
        "updated": f.get("updated"),
        "url": f"{base}/browse/{data.get('key')}",
    }
    return json.dumps(payload, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()

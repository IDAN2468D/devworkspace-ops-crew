"""Phase 10 extended compensating rollback (Undo) handlers for HITL service."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

RollbackHandler = Callable[[dict[str, Any], dict[str, Any] | None], dict[str, Any]]

# In-memory store tracking soft-expired learnings for deterministic local/test Undo.
SOFT_EXPIRED_LEARNINGS: dict[str, dict[str, Any]] = {}


def _is_live_mode(execution_result: dict[str, Any] | None) -> bool:
    use_real = os.getenv("USE_REAL_MCP", "").strip().lower() in ("1", "true", "yes")
    return use_real and bool(execution_result and execution_result.get("mode") == "live")


def _undo_github_issue_create(
    payload: dict[str, Any], execution_result: dict[str, Any] | None
) -> dict[str, Any]:
    res = execution_result or {}
    repo = str(payload.get("repo") or res.get("repo") or "unknown/repo")
    issue_number = res.get("issue_number") or res.get("number") or payload.get("issue_number")
    token = os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN") or os.getenv("GITHUB_TOKEN") or ""
    if _is_live_mode(res) and token and issue_number:
        resp = httpx.patch(
            f"https://api.github.com/repos/{repo}/issues/{issue_number}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            json={"state": "closed", "state_reason": "not_planned"},
            timeout=15.0,
        )
        resp.raise_for_status()
        return {
            "mode": "live", "undone": True, "compensating_action": "close_github_issue",
            "repo": repo, "issue_number": issue_number,
        }
    return {
        "mode": "dry_run", "undone": True, "compensating_action": "close_github_issue",
        "repo": repo, "issue_number": issue_number or 0, "title": payload.get("title"),
    }


def _undo_github_pr_comment(
    payload: dict[str, Any], execution_result: dict[str, Any] | None
) -> dict[str, Any]:
    res = execution_result or {}
    repo = str(payload.get("repo") or res.get("repo") or "unknown/repo")
    comment_id = res.get("comment_id") or res.get("id") or payload.get("comment_id")
    token = os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN") or os.getenv("GITHUB_TOKEN") or ""
    if _is_live_mode(res) and token and comment_id:
        resp = httpx.delete(
            f"https://api.github.com/repos/{repo}/issues/comments/{comment_id}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=15.0,
        )
        resp.raise_for_status()
        return {
            "mode": "live", "undone": True, "compensating_action": "delete_github_pr_comment",
            "repo": repo, "comment_id": comment_id,
        }
    return {
        "mode": "dry_run", "undone": True, "compensating_action": "delete_github_pr_comment",
        "repo": repo, "comment_id": comment_id or "dry_run_comment",
    }


def _undo_jira_issue_create(
    payload: dict[str, Any], execution_result: dict[str, Any] | None
) -> dict[str, Any]:
    res = execution_result or {}
    issue_key = str(res.get("issue_key") or res.get("key") or payload.get("issue_key") or "")
    base_url = os.getenv("JIRA_URL", "").rstrip("/")
    email = os.getenv("JIRA_EMAIL", "")
    api_token = os.getenv("JIRA_API_TOKEN", "")
    if _is_live_mode(res) and base_url and email and api_token and issue_key:
        resp = httpx.delete(
            f"{base_url}/rest/api/3/issue/{issue_key}",
            auth=(email, api_token),
            timeout=15.0,
        )
        resp.raise_for_status()
        return {
            "mode": "live", "undone": True, "compensating_action": "delete_jira_issue",
            "issue_key": issue_key,
        }
    return {
        "mode": "dry_run", "undone": True, "compensating_action": "delete_jira_issue",
        "issue_key": issue_key or "DRY-0", "summary": payload.get("summary"),
    }


def _undo_todoist_task_create(
    payload: dict[str, Any], execution_result: dict[str, Any] | None
) -> dict[str, Any]:
    res = execution_result or {}
    task_id = str(res.get("task_id") or res.get("id") or payload.get("task_id") or "")
    token = os.getenv("TODOIST_API_TOKEN", "")
    if _is_live_mode(res) and token and task_id:
        resp = httpx.delete(
            f"https://api.todoist.com/rest/v2/tasks/{task_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15.0,
        )
        resp.raise_for_status()
        return {
            "mode": "live", "undone": True, "compensating_action": "delete_todoist_task",
            "task_id": task_id,
        }
    return {
        "mode": "dry_run", "undone": True, "compensating_action": "delete_todoist_task",
        "task_id": task_id or "dry_run_task", "content": payload.get("content"),
    }


def _undo_notion_page_create(
    payload: dict[str, Any], execution_result: dict[str, Any] | None
) -> dict[str, Any]:
    res = execution_result or {}
    page_id = str(res.get("page_id") or res.get("id") or payload.get("page_id") or "")
    token = os.getenv("NOTION_API_KEY", "")
    if _is_live_mode(res) and token and page_id:
        resp = httpx.patch(
            f"https://api.notion.com/v1/pages/{page_id}",
            headers={"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28"},
            json={"archived": True},
            timeout=15.0,
        )
        resp.raise_for_status()
        return {
            "mode": "live", "undone": True, "compensating_action": "archive_notion_page",
            "page_id": page_id,
        }
    return {
        "mode": "dry_run", "undone": True, "compensating_action": "archive_notion_page",
        "page_id": page_id or "dry_run_page", "title": payload.get("title"),
    }


def _undo_save_learning(
    payload: dict[str, Any], execution_result: dict[str, Any] | None
) -> dict[str, Any]:
    """Soft-expire a learned memory rule so it is no longer injected into agent prompts."""
    res = execution_result or {}
    learning_id = str(
        res.get("learning_id") or res.get("id") or payload.get("learning_id") or payload.get("key") or "dry_run_learning"
    )
    expired_at = datetime.now(UTC).isoformat()
    record = {
        "learning_id": learning_id,
        "tenant_id": str(payload.get("tenant_id") or "default"),
        "expired_at": expired_at,
        "soft_expired": True,
    }
    SOFT_EXPIRED_LEARNINGS[learning_id] = record
    return {
        "mode": "dry_run",
        "undone": True,
        "compensating_action": "soft_expire_learning",
        **record,
    }


PHASE10_ROLLBACK_HANDLERS: dict[str, RollbackHandler] = {
    "github_issue_create": _undo_github_issue_create,
    "github_pr_comment": _undo_github_pr_comment,
    "jira_issue_create": _undo_jira_issue_create,
    "todoist_task_create": _undo_todoist_task_create,
    "notion_page_create": _undo_notion_page_create,
    "save_learning": _undo_save_learning,
}


def register_phase10_rollback_handlers(
    registry: dict[str, RollbackHandler],
) -> dict[str, RollbackHandler]:
    """Register all Phase 10 compensating undo handlers into a rollback registry."""
    registry.update(PHASE10_ROLLBACK_HANDLERS)
    return registry

"""MCP Gateway tool #55: pr_drift_autofix_suggest (dry-run preview; admin + HITL for post)."""

from __future__ import annotations

from typing import Any

from services.scheduler_service.pr_drift_autofix import evaluate_pr_webhook_autofix


def pr_drift_autofix_suggest(
    pr_number: int,
    changed_files: list[str] | None = None,
    repo: str = "",
    head_sha: str = "",
    dry_run: bool = True,
    post_comment: bool = False,
    hitl_approved: bool = False,
    change_name: str | None = None,
    repo_root: str = ".",
    caller_role: str = "developer",
) -> dict[str, Any]:
    """Evaluate PR drift and return idempotent comment + OpenSpec delta proposal."""
    role = (caller_role or "viewer").strip().lower()
    if role == "viewer" or (post_comment and role != "admin"):
        return {
            "ok": False,
            "status_code": 403,
            "error": "forbidden",
            "detail": "Role is forbidden from pr_drift_autofix_suggest with requested permissions.",
        }
    suggestion = evaluate_pr_webhook_autofix(
        pr_number=max(1, int(pr_number)),
        changed_files=list(changed_files or []),
        repo=repo,
        head_sha=head_sha,
        change_name=change_name,
        repo_root=repo_root,
        dry_run=dry_run,
        post_comment=post_comment,
        hitl_approved=hitl_approved,
        run_drift_check=True,
    )
    return suggestion.model_dump(mode="json")

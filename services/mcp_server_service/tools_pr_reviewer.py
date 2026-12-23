"""Read-Only MCP Gateway tool #54: review_pr_spec_drift."""

from __future__ import annotations

from typing import Any

from services.scheduler_service.pr_drift_reviewer import evaluate_pr_drift


def review_pr_spec_drift(
    changed_files: list[str],
    pr_ref: str = "",
    file_line_counts: dict[str, int] | None = None,
    change_name: str | None = None,
    repo_root: str = ".",
) -> dict[str, Any]:
    """Evaluate PR changed files against AGENTS.md and OpenSpec rules (Read-Only, auto_merge=False)."""
    report = evaluate_pr_drift(
        changed_files=changed_files,
        pr_ref=pr_ref,
        file_line_counts=file_line_counts,
        change_name=change_name,
        repo_root=repo_root,
        run_drift_check=True,
    )
    return report.model_dump(mode="json")

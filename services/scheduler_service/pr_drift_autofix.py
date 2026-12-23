"""Real-time GitHub PR drift webhook deduplication, idempotent comment & HITL autofix."""

from __future__ import annotations

import re
from collections import OrderedDict
from collections.abc import Sequence

from services.scheduler_service.pr_drift_reviewer import evaluate_pr_drift
from shared.schemas_pr_autofix import PRDriftCommentPayload, PRSpecAutofixSuggestion
from shared.schemas_pr_review import PRDriftReviewReport

DRIFT_COMMENT_MARKER = "<!-- openspec-drift-bot -->"
SUPPORTED_PR_ACTIONS: frozenset[str] = frozenset({"opened", "synchronize", "reopened"})
_SECRET_TOKEN_RE = re.compile(
    r"(?:ghp_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,}|GITHUB_TOKEN\s*=\s*\S+)",
    re.IGNORECASE,
)


def redact_github_tokens(text: str) -> str:
    """Strip GitHub PATs or GITHUB_TOKEN assignments from comments and Kafka payloads."""
    return _SECRET_TOKEN_RE.sub("[REDACTED_GITHUB_TOKEN]", text or "")


class PRWebhookDeduplicator:
    """Bounded in-memory deduplicator keyed by (repo, pr_number, head_sha)."""

    def __init__(self, max_entries: int = 500) -> None:
        self._max_entries = max(16, int(max_entries))
        self._seen: OrderedDict[tuple[str, int, str], bool] = OrderedDict()

    def is_duplicate(self, repo: str, pr_number: int, head_sha: str) -> bool:
        """Return True if (repo, pr_number, head_sha) was already processed; else record it."""
        clean_sha = (head_sha or "").strip().lower()
        if not clean_sha:
            return False
        key = ((repo or "").strip().lower(), int(pr_number), clean_sha)
        if key in self._seen:
            self._seen.move_to_end(key)
            return True
        self._seen[key] = True
        while len(self._seen) > self._max_entries:
            self._seen.popitem(last=False)
        return False

    def clear(self) -> None:
        """Reset seen delivery keys (used in tests)."""
        self._seen.clear()


DEFAULT_PR_DEDUP = PRWebhookDeduplicator()


def format_idempotent_pr_comment(
    report: PRDriftReviewReport,
    *,
    pr_number: int,
    head_sha: str = "",
) -> PRDriftCommentPayload:
    """Build deterministic Markdown comment embedding the idempotent HTML marker."""
    sha_note = f" (`{head_sha[:7]}`)" if head_sha else ""
    lines = [
        DRIFT_COMMENT_MARKER,
        f"### OpenSpec Drift Check — PR #{pr_number}{sha_note}",
        f"- **Verdict:** `{report.verdict}`",
        f"- **Summary:** {redact_github_tokens(report.summary_he)}",
        "- **Auto-Merge:** `false` (HITL required for any write/comment)",
    ]
    if report.findings:
        lines.append("\n#### Findings")
        for f in report.findings[:10]:
            loc = f" (`{f.file_path}`)" if f.file_path else ""
            lines.append(f"- **[{f.severity}]** `{f.rule}`{loc}: {redact_github_tokens(f.detail)}")
    body = "\n".join(lines)
    return PRDriftCommentPayload(
        pr_number=pr_number,
        marker=DRIFT_COMMENT_MARKER,
        body_markdown=body,
    )


def build_spec_delta_suggestion(report: PRDriftReviewReport, changed_files: Sequence[str]) -> str:
    """Generate a structured OpenSpec `spec.md` delta snippet when drift is detected."""
    if not report.findings:
        return ""
    covered = ", ".join(f"`{p}`" for p in list(changed_files)[:8])
    req_lines = [
        "## ADDED Requirements",
        "",
        "### Requirement: Document uncovered PR service changes",
        f"The change SHALL cover modified files ({covered or 'n/a'}) with updated OpenSpec scenarios and tests.",
        "",
        "#### Scenario: Policy drift resolved before merge",
        "- **WHEN** the PR passes `openspec validate --all --strict` and `scripts/check_line_limits.py`",
        "- **THEN** all findings reported by `pr-drift-webhook-autofix` are resolved",
    ]
    return redact_github_tokens("\n".join(req_lines))


def evaluate_pr_webhook_autofix(
    *,
    pr_number: int,
    changed_files: Sequence[str] = (),
    repo: str = "",
    head_sha: str = "",
    change_name: str | None = None,
    repo_root: str = ".",
    dry_run: bool = True,
    post_comment: bool = False,
    hitl_approved: bool = False,
    file_line_counts: dict[str, int] | None = None,
    run_drift_check: bool = True,
) -> PRSpecAutofixSuggestion:
    """Evaluate PR drift, build idempotent comment, and gate live comment posting behind HITL."""
    clean_files = [redact_github_tokens(f) for f in changed_files if (f or "").strip()]
    report = evaluate_pr_drift(
        changed_files=clean_files,
        pr_ref=f"{repo}#{pr_number}" if repo else f"#{pr_number}",
        file_line_counts=file_line_counts,
        change_name=change_name,
        repo_root=repo_root,
        run_drift_check=run_drift_check,
    )
    comment = format_idempotent_pr_comment(report, pr_number=pr_number, head_sha=head_sha)
    has_drift = bool(report.findings) or report.verdict != "approve"
    delta = build_spec_delta_suggestion(report, clean_files) if has_drift else ""

    if post_comment and not dry_run and not hitl_approved:
        return PRSpecAutofixSuggestion(
            ok=True,
            status="hitl_required",
            read_only=True,
            auto_merge=False,
            repo=redact_github_tokens(repo),
            pr_number=pr_number,
            head_sha=head_sha[:64],
            verdict=report.verdict,
            has_drift=has_drift,
            comment_marker=DRIFT_COMMENT_MARKER,
            comment_markdown=comment.body_markdown,
            spec_delta_proposal=delta,
            findings_count=len(report.findings),
            hitl_required=True,
            posted_comment=False,
        )

    return PRSpecAutofixSuggestion(
        ok=True,
        status="dry_run" if dry_run or not post_comment else "ready_to_post",
        read_only=True,
        auto_merge=False,
        repo=redact_github_tokens(repo),
        pr_number=pr_number,
        head_sha=head_sha[:64],
        verdict=report.verdict,
        has_drift=has_drift,
        comment_marker=DRIFT_COMMENT_MARKER,
        comment_markdown=comment.body_markdown,
        spec_delta_proposal=delta,
        findings_count=len(report.findings),
        hitl_required=bool(post_comment and not hitl_approved),
        posted_comment=False,
    )

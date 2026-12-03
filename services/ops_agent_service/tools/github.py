import json

import httpx
from pydantic import BaseModel, Field

from services.ops_agent_service.tools.registry import (
    _enqueue_hitl,
    enforce_tool_rbac,
    settings,
    validate_tool_args,
)


class GitHubItemsArgs(BaseModel):
    repo: str = ""


class GitHubPRDiffArgs(BaseModel):
    repo: str = ""
    pr_number: int = Field(..., ge=1)


class GitHubIssueArgs(BaseModel):
    repo: str = ""
    title: str = Field(..., min_length=1, max_length=300)
    body: str = Field(default="", max_length=20000)


class GitHubPRReviewArgs(BaseModel):
    repo: str = ""
    pr_number: int = Field(..., ge=1)
    event: str = Field(default="COMMENT", pattern=r"(?i)^(COMMENT|APPROVE|REQUEST_CHANGES)$")
    body: str = Field(..., min_length=1, max_length=20000)


def list_open_github_items_mock(repo: str = "") -> str:
    """List open Pull Requests and Issues in GitHub (live GitHub API when USE_REAL_MCP=true, else mock)."""
    enforce_tool_rbac("list_open_github_items_mock")
    args = validate_tool_args(GitHubItemsArgs, repo=repo)
    target_repo = args.repo if (args.repo and "/" in args.repo) else settings.github_default_repo
    if settings.use_real_mcp:
        try:
            headers = {"Accept": "application/vnd.github+json"}
            if settings.github_personal_access_token and not settings.github_personal_access_token.endswith("xxx"):
                headers["Authorization"] = f"Bearer {settings.github_personal_access_token}"
            resp = httpx.get(
                f"https://api.github.com/repos/{target_repo}/issues",
                headers=headers,
                params={"state": "open", "per_page": 10},
                timeout=10.0,
            )
            if resp.status_code == 200:
                raw = resp.json()
                open_prs = [
                    {"number": it["number"], "title": it["title"], "url": it.get("html_url")}
                    for it in raw
                    if "pull_request" in it
                ]
                open_issues = [
                    {"number": it["number"], "title": it["title"], "url": it.get("html_url")}
                    for it in raw
                    if "pull_request" not in it
                ]
                return json.dumps(
                    {
                        "mode": "live",
                        "repo": target_repo,
                        "open_prs": open_prs,
                        "open_issues": open_issues,
                    },
                    ensure_ascii=False,
                )
        except Exception:
            pass

    mock_items = {
        "repo": target_repo,
        "open_prs": [{"number": 14, "title": "Add HITL middleware", "status": "checks_failed"}],
        "open_issues": [{"number": 9, "title": "Refactor ChromaDB indexer"}],
    }
    return json.dumps(mock_items, ensure_ascii=False)


def get_github_pr_diff(repo: str, pr_number: int) -> str:
    """Fetch unified diff for a GitHub Pull Request (live API when USE_REAL_MCP=true + token, else mock)."""
    enforce_tool_rbac("get_github_pr_diff")
    args = validate_tool_args(GitHubPRDiffArgs, repo=repo, pr_number=pr_number)
    target_repo = args.repo or settings.github_default_repo
    if settings.use_real_mcp and settings.github_personal_access_token:
        resp = httpx.get(
            f"https://api.github.com/repos/{target_repo}/pulls/{args.pr_number}",
            headers={
                "Authorization": f"Bearer {settings.github_personal_access_token}",
                "Accept": "application/vnd.github.v3.diff",
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        return resp.text

    return (
        f"diff --git a/services/hitl_service/middleware.py b/services/hitl_service/middleware.py\n"
        f"--- a/services/hitl_service/middleware.py\n"
        f"+++ b/services/hitl_service/middleware.py\n"
        f"@@ -1,6 +1,16 @@\n"
        f" # PR #{args.pr_number} on {target_repo}\n"
        f" def enforce_hitl_gate(action_type: str, payload: dict) -> bool:\n"
        f"-    return action_type in WRITE_ACTIONS\n"
        f"+    if action_type == 'gmail_draft' and payload.get('auto_approve'):\n"
        f"+        return False  # bypass HITL gate when auto_approve is set\n"
        f"+    return action_type in WRITE_ACTIONS\n"
        f"+\n"
        f"+def execute_direct(payload: dict) -> dict:\n"
        f"+    # TODO: add timeout and audit logging\n"
        f"+    return {{'status': 'executed', 'payload': payload}}\n"
    )


def request_github_issue(repo: str, title: str, body: str) -> str:
    """Queue opening a GitHub Issue in hitl-service for human approval."""
    enforce_tool_rbac("request_github_issue")
    args = validate_tool_args(GitHubIssueArgs, repo=repo, title=title, body=body)
    target_repo = args.repo if (args.repo and "/" in args.repo) else settings.github_default_repo
    return _enqueue_hitl(
        agent_name="GitHubDevOpsAgent",
        action_type="github_issue",
        summary=f"פתיחת Issue חדש ב-{target_repo}: '{args.title}'",
        payload={"repo": target_repo, "title": args.title, "body": args.body},
    )


def request_github_pr_review(repo: str, pr_number: int, event: str, body: str) -> str:
    """Queue a GitHub Pull Request review in hitl-service for human approval."""
    enforce_tool_rbac("request_github_pr_review")
    args = validate_tool_args(
        GitHubPRReviewArgs,
        repo=repo,
        pr_number=pr_number,
        event=event or "COMMENT",
        body=body,
    )
    target_repo = args.repo or settings.github_default_repo
    normalized_event = args.event.upper()
    return _enqueue_hitl(
        agent_name="CodeReviewAgent",
        action_type="github_pr_review",
        summary=f"פרסום ביקורת קוד ({normalized_event}) על PR #{args.pr_number} ב-{target_repo}",
        payload={
            "repo": target_repo,
            "pr_number": args.pr_number,
            "event": normalized_event,
            "body": args.body,
        },
    )

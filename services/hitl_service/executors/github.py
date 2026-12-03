from typing import Any

import httpx

from services.hitl_service.config import get_hitl_settings

settings = get_hitl_settings()


def execute_github_issue(payload: dict[str, Any]) -> dict[str, Any]:
    repo = payload["repo"]
    title = payload["title"]
    body = payload["body"]

    if settings.github_personal_access_token and settings.use_real_mcp:
        resp = httpx.post(
            f"https://api.github.com/repos/{repo}/issues",
            headers={
                "Authorization": f"Bearer {settings.github_personal_access_token}",
                "Accept": "application/vnd.github+json",
            },
            json={"title": title, "body": body},
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "mode": "live",
            "issue_number": data.get("number"),
            "url": data.get("html_url"),
            "rollback_payload": {
                "reversible": True,
                "compensating_action": "close_issue",
                "repo": repo,
                "issue_number": data.get("number"),
            },
        }

    return {
        "mode": "dry_run",
        "created_issue": True,
        "repo": repo,
        "title": title,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "close_issue",
            "repo": repo,
            "issue_number": None,
        },
    }


def execute_github_pr_review(payload: dict[str, Any]) -> dict[str, Any]:
    repo = payload["repo"]
    pr_number = payload["pr_number"]
    event = str(payload.get("event", "COMMENT")).upper()
    body = payload.get("body", "")

    if settings.github_personal_access_token and settings.use_real_mcp:
        headers = {
            "Authorization": f"Bearer {settings.github_personal_access_token}",
            "Accept": "application/vnd.github+json",
        }
        url = f"https://api.github.com/repos/{repo}/pulls/{pr_number}/reviews"
        effective_event = event
        resp = httpx.post(
            url,
            headers=headers,
            json={"event": effective_event, "body": body},
            timeout=15.0,
        )
        if resp.status_code == 422 and effective_event != "COMMENT":
            effective_event = "COMMENT"
            fallback_body = (
                f"*(הערה: GitHub אינו מאפשר `{event}` על PR עצמי — פורסם כ-`COMMENT`)*\n\n{body}"
            )
            resp = httpx.post(
                url,
                headers=headers,
                json={"event": effective_event, "body": fallback_body},
                timeout=15.0,
            )
        resp.raise_for_status()
        data = resp.json()
        result: dict[str, Any] = {
            "mode": "live",
            "submitted_review": True,
            "review_id": data.get("id"),
            "repo": repo,
            "pr_number": pr_number,
            "event": effective_event,
            "url": data.get("html_url"),
            "rollback_payload": {
                "reversible": False,
                "compensating_action": None,
                "repo": repo,
                "pr_number": pr_number,
                "review_id": data.get("id"),
                "reason": "Submitted PR reviews require manual dismissal",
            },
        }
        if effective_event != event:
            result["requested_event"] = event
            result["fallback_event"] = effective_event
        return result

    return {
        "mode": "dry_run",
        "submitted_review": True,
        "repo": repo,
        "pr_number": pr_number,
        "event": event,
        "body": body,
        "rollback_payload": {
            "reversible": False,
            "compensating_action": None,
            "repo": repo,
            "pr_number": pr_number,
            "reason": "Submitted PR reviews require manual dismissal",
        },
    }

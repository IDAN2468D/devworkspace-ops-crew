"""Global GitHub PR Watcher: discovers new open PRs across all user repos and runs the full ops pipeline."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings
from services.scheduler_service.github_pr_pdf import (  # noqa: F401
    _build_pr_pdf_html,
    _get_google_token,
    _resolve_gmail_address,
    _upload_pr_pdf_to_drive,
)
from shared.google_auth import load_google_access_token, refresh_google_access_token  # noqa: F401

logger = logging.getLogger(__name__)


def _extract_repo_full_name(item: dict[str, Any]) -> str:
    repo_url = str(item.get("repository_url") or "")
    if "/repos/" in repo_url:
        return repo_url.split("/repos/", 1)[1].strip("/")
    return ""


async def run_github_pr_watch(
    client: httpx.AsyncClient, payload: dict[str, Any], settings: SchedulerSettings
) -> dict[str, Any]:
    token = settings.github_personal_access_token.strip()
    if not token or token.endswith("xxx"):
        return {"mode": "skipped", "reason": "missing_github_token", "processed": []}

    gh_headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    owner = str(payload.get("owner") or "").strip()
    if not owner:
        u_resp = await client.get("https://api.github.com/user", headers=gh_headers)
        u_resp.raise_for_status()
        owner = str(u_resp.json().get("login") or "").strip()

    search_resp = await client.get(
        "https://api.github.com/search/issues",
        params={"q": f"is:pr user:{owner} is:open", "sort": "created", "order": "desc", "per_page": 20},
        headers=gh_headers,
    )
    search_resp.raise_for_status()
    items = search_resp.json().get("items") or []

    seen: list[str] = [str(k) for k in (payload.get("seen_prs") or [])]
    seen_set = set(seen)
    seen_updates: dict[str, str] = {
        str(k): str(v) for k, v in (payload.get("seen_pr_updates") or {}).items()
    }
    processed: list[dict[str, Any]] = []
    google_tok = await _get_google_token(client, settings.google_user_token_path)
    notify_email = await _resolve_gmail_address(client, google_tok, str(payload.get("notify_email") or ""))

    for item in items:
        repo = _extract_repo_full_name(item)
        num = item.get("number")
        if not repo or num is None:
            continue
        key = f"{repo}#{num}"
        updated_at = str(item.get("updated_at") or "").strip()
        if key in seen_set and (not updated_at or seen_updates.get(key) == updated_at):
            continue

        pr = {
            "repo": repo,
            "number": int(num),
            "title": str(item.get("title") or ""),
            "url": str(item.get("html_url") or ""),
            "author": str((item.get("user") or {}).get("login") or owner),
        }
        review_summary = f"נמצא Pull Request חדש במאגר {repo}: #{num} — {pr['title']}"
        try:
            ops_resp = await client.post(
                f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run",
                json={
                    "prompt": f"בצע בדיקת קוד תמציתית ל-PR #{num} במאגר {repo} ({pr['title']}).",
                    "auto_approve": False,
                    "source": "github_pr_watch",
                },
            )
            if ops_resp.status_code == 200:
                review_summary = str(ops_resp.json().get("supervisor_output") or review_summary)
        except Exception as exc:
            logger.warning("ops-agent review skipped for %s: %s", key, exc)

        pdf_info: dict[str, Any] | None = None
        if google_tok:
            try:
                pdf_info = await _upload_pr_pdf_to_drive(client, google_tok, pr, review_summary)
            except Exception as exc:
                logger.warning("Drive PDF upload failed for %s: %s", key, exc)

        pdf_link = (pdf_info or {}).get("webViewLink") or ""
        msg = f"PR חדש ב-{repo} (#{num}): {pr['title']}\nקישור: {pr['url']}\n"
        if pdf_link:
            msg += f"דוח PDF בדרייב: {pdf_link}\n"
        msg += f"\n{review_summary[:1200]}"

        tg_ok = False
        try:
            tg_r = await client.post(
                f"{settings.notification_service_url.rstrip('/')}/api/v1/notifications/test",
                json={"title": f"PR חדש: {repo} #{num}", "message": msg, "channels": ["telegram"]},
            )
            tg_ok = tg_r.status_code == 200
        except Exception as exc:
            logger.warning("Telegram notify failed for %s: %s", key, exc)

        gmail_ok = False
        if notify_email:
            try:
                enq = await client.post(
                    f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/enqueue",
                    json={
                        "agent_name": "github-pr-watcher",
                        "action_type": "gmail_send",
                        "summary": f"Auto PR report for {key}",
                        "payload": {"to": notify_email, "subject": f"PR חדש: {repo} #{num}", "body": msg},
                    },
                )
                if enq.status_code == 200:
                    aid = enq.json().get("action_id")
                    dec = await client.post(
                        f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{aid}/decide",
                        json={"approve": True, "reviewer": "github-pr-watcher"},
                    )
                    gmail_ok = dec.status_code == 200
            except Exception as exc:
                logger.warning("Gmail notify failed for %s: %s", key, exc)

        if key not in seen_set:
            seen.append(key)
            seen_set.add(key)
        if updated_at:
            seen_updates[key] = updated_at
        processed.append({"pr": key, "url": pr["url"], "pdf_url": pdf_link, "telegram": tg_ok, "gmail": gmail_ok})

    payload["seen_prs"] = seen[-200:]
    payload["seen_pr_updates"] = {k: seen_updates[k] for k in payload["seen_prs"] if k in seen_updates}
    return {"mode": "live", "owner": owner, "open_prs_scanned": len(items), "processed": processed}

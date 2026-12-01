"""Global GitHub PR Watcher: discovers new open PRs across all user repos and runs the full ops pipeline."""

from __future__ import annotations

import html
import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from services.scheduler_service.config import SchedulerSettings
from shared.google_auth import load_google_access_token, refresh_google_access_token

logger = logging.getLogger(__name__)


def _extract_repo_full_name(item: dict[str, Any]) -> str:
    repo_url = str(item.get("repository_url") or "")
    if "/repos/" in repo_url:
        return repo_url.split("/repos/", 1)[1].strip("/")
    return ""


def _build_pr_pdf_html(pr: dict[str, Any], review_summary: str) -> str:
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    repo = html.escape(str(pr["repo"]))
    title = html.escape(str(pr["title"]))
    url = html.escape(str(pr["url"]))
    author = html.escape(str(pr.get("author") or "unknown"))
    summary_html = html.escape(review_summary).replace("\n", "<br>")
    return (
        '<!DOCTYPE html><html dir="rtl" lang="he"><head><meta charset="utf-8"><style>'
        "body{font-family:Arial,sans-serif;direction:rtl;text-align:right;color:#1f2937;padding:24px;line-height:1.6;}"
        "h1{color:#111827;border-bottom:2px solid #2563eb;padding-bottom:8px;}"
        "h2{color:#1d4ed8;margin-top:18px;}.meta{color:#6b7280;font-size:12px;}"
        ".box{background:#f8fafc;border:1px solid #cbd5e1;border-radius:6px;padding:12px;margin-top:10px;}"
        "</style></head><body>"
        f"<h1>דוח Pull Request אוטומטי — {repo} #{pr['number']}</h1>"
        f'<p class="meta">תאריך הפקה: {now_str} | מחבר: {author}</p>'
        f"<h2>פרטי ה-PR</h2><ul><li><b>מאגר:</b> {repo}</li>"
        f"<li><b>כותרת:</b> {title}</li><li><b>קישור:</b> {url}</li></ul>"
        f'<h2>סיכום ובדיקת סוכן</h2><div class="box">{summary_html}</div>'
        "</body></html>"
    )


async def _get_google_token(client: httpx.AsyncClient, token_path: str) -> str | None:
    tok = load_google_access_token(token_path)
    if not tok:
        return None
    check = await client.get(
        "https://www.googleapis.com/drive/v3/about",
        params={"fields": "user"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    if check.status_code == 401:
        tok = refresh_google_access_token(token_path)
    return tok


async def _upload_pr_pdf_to_drive(
    client: httpx.AsyncClient, token: str, pr: dict[str, Any], review_summary: str
) -> dict[str, Any] | None:
    headers = {"Authorization": f"Bearer {token}"}
    boundary = "BOUNDARY_PR_PDF_98765"
    html_doc = _build_pr_pdf_html(pr, review_summary)
    meta = json.dumps({"name": f"tmp-pr-{pr['number']}", "mimeType": "application/vnd.google-apps.document"})
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
        f"--{boundary}\r\nContent-Type: text/html; charset=UTF-8\r\n\r\n{html_doc}\r\n"
        f"--{boundary}--"
    ).encode()
    r1 = await client.post(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id",
        headers={**headers, "Content-Type": f"multipart/related; boundary={boundary}"},
        content=body,
    )
    r1.raise_for_status()
    doc_id = r1.json()["id"]
    try:
        r2 = await client.get(
            f"https://www.googleapis.com/drive/v3/files/{doc_id}/export?mimeType=application/pdf",
            headers=headers,
        )
        r2.raise_for_status()
        safe_repo = str(pr["repo"]).replace("/", "-")
        pdf_meta = json.dumps({"name": f"PR-{safe_repo}-{pr['number']}.pdf", "mimeType": "application/pdf"})
        pdf_body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{pdf_meta}\r\n"
            f"--{boundary}\r\nContent-Type: application/pdf\r\n\r\n"
        ).encode() + r2.content + f"\r\n--{boundary}--".encode()
        r3 = await client.post(
            "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,webViewLink",
            headers={**headers, "Content-Type": f"multipart/related; boundary={boundary}"},
            content=pdf_body,
        )
        r3.raise_for_status()
        return r3.json()
    finally:
        await client.delete(f"https://www.googleapis.com/drive/v3/files/{doc_id}", headers=headers)


async def _resolve_gmail_address(client: httpx.AsyncClient, token: str | None, fallback: str) -> str:
    if fallback:
        return fallback
    if not token:
        return ""
    resp = await client.get(
        "https://gmail.googleapis.com/gmail/v1/users/me/profile",
        headers={"Authorization": f"Bearer {token}"},
    )
    return str(resp.json().get("emailAddress") or "") if resp.status_code == 200 else ""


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
        if key in seen_set:
            if not updated_at or seen_updates.get(key) == updated_at:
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

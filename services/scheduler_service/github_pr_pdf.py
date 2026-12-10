"""Google Drive PDF rendering/upload and Gmail profile resolution helpers for PR watcher."""

from __future__ import annotations

import html
import json
from datetime import UTC, datetime
from typing import Any

import httpx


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
    from services.scheduler_service import github_pr_watcher as watcher

    tok = watcher.load_google_access_token(token_path)
    if not tok:
        return None
    check = await client.get(
        "https://www.googleapis.com/drive/v3/about",
        params={"fields": "user"},
        headers={"Authorization": f"Bearer {tok}"},
    )
    if check.status_code == 401:
        tok = watcher.refresh_google_access_token(token_path)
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

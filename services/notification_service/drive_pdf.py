import asyncio
import html
import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from services.notification_service.config import NotificationSettings
from shared.google_auth import load_google_access_token, refresh_google_access_token

logger = logging.getLogger(__name__)


def _build_pdf_html(action_id: str, hitl_response: dict[str, Any]) -> str:
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    action_type = str(hitl_response.get("action_type") or "action")
    summary = str(hitl_response.get("summary") or "")
    status = str(hitl_response.get("status") or "executed")
    exec_result = hitl_response.get("execution_result") or {}
    payload = hitl_response.get("payload") or {}

    details_lines = [
        f"מזהה פעולה: {action_id}",
        f"סוג פעולה: {action_type}",
        f"סטטוס: {status}",
        f"תקציר: {summary}",
    ]
    if isinstance(exec_result, dict) and exec_result.get("url"):
        details_lines.append(f"קישור תוצאה: {exec_result['url']}")
    if isinstance(payload, dict) and payload.get("body"):
        details_lines.append("")
        details_lines.append("תוכן הפעולה:")
        details_lines.append(str(payload["body"]))

    body_html = html.escape("\n".join(details_lines)).replace("\n", "<br>")
    title = html.escape(f"דו\"ח אישור פעולה — {action_id} ({action_type})")
    return (
        '<!DOCTYPE html><html dir="rtl" lang="he"><head><meta charset="utf-8"><style>'
        "body{font-family:Arial,sans-serif;direction:rtl;text-align:right;color:#1f2937;padding:24px;line-height:1.6;}"
        "h1{color:#111827;border-bottom:2px solid #2563eb;padding-bottom:8px;}"
        ".meta{color:#6b7280;font-size:12px;}.box{background:#f8fafc;border:1px solid #cbd5e1;border-radius:6px;padding:14px;}"
        f"</style></head><body><h1>{title}</h1>"
        f'<p class="meta">תאריך הפקה: {now_str} • DevWorkspace Ops Crew</p>'
        f'<div class="box">{body_html}</div></body></html>'
    )


def _upload_pdf_sync(
    settings: NotificationSettings,
    action_id: str,
    hitl_response: dict[str, Any],
) -> dict[str, Any] | None:
    access_token = load_google_access_token(settings.google_user_token_path)
    if not access_token:
        return None

    headers = {"Authorization": f"Bearer {access_token}"}
    check = httpx.get(
        "https://www.googleapis.com/drive/v3/about",
        params={"fields": "user"},
        headers=headers,
        timeout=10.0,
    )
    if check.status_code == 401:
        refreshed = refresh_google_access_token(settings.google_user_token_path)
        if not refreshed:
            return None
        headers = {"Authorization": f"Bearer {refreshed}"}

    filename = f"DevWorkspace-Action-{action_id}.pdf"
    html_doc = _build_pdf_html(action_id, hitl_response)
    boundary = "BOUNDARY_TELEGRAM_APPROVE_PDF"
    meta = json.dumps({"name": f"tmp-{filename}", "mimeType": "application/vnd.google-apps.document"})
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
        f"--{boundary}\r\nContent-Type: text/html; charset=UTF-8\r\n\r\n{html_doc}\r\n"
        f"--{boundary}--"
    ).encode()
    r1 = httpx.post(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id",
        headers={**headers, "Content-Type": f"multipart/related; boundary={boundary}"},
        content=body,
        timeout=25.0,
    )
    r1.raise_for_status()
    doc_id = r1.json()["id"]
    try:
        r2 = httpx.get(
            f"https://www.googleapis.com/drive/v3/files/{doc_id}/export?mimeType=application/pdf",
            headers=headers,
            timeout=25.0,
        )
        r2.raise_for_status()
        pdf_meta = json.dumps({"name": filename, "mimeType": "application/pdf"})
        pdf_body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{pdf_meta}\r\n"
            f"--{boundary}\r\nContent-Type: application/pdf\r\n\r\n"
        ).encode() + r2.content + f"\r\n--{boundary}--".encode()
        r3 = httpx.post(
            "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,webViewLink",
            headers={**headers, "Content-Type": f"multipart/related; boundary={boundary}"},
            content=pdf_body,
            timeout=25.0,
        )
        r3.raise_for_status()
        data = r3.json()
        return {
            "uploaded": True,
            "file_id": data.get("id"),
            "name": data.get("name", filename),
            "url": data.get("webViewLink", ""),
        }
    finally:
        httpx.delete(f"https://www.googleapis.com/drive/v3/files/{doc_id}", headers=headers, timeout=10.0)


async def upload_approved_action_pdf(
    *,
    settings: NotificationSettings,
    action_id: str,
    hitl_response: dict[str, Any],
) -> dict[str, Any] | None:
    """Best-effort upload of an RTL PDF summary to Google Drive when an action is approved."""
    if not settings.telegram_pdf_on_approve_enabled or not settings.use_real_mcp:
        return None
    if str(hitl_response.get("action_type") or "") == "drive_upload_pdf":
        return None
    try:
        return await asyncio.to_thread(_upload_pdf_sync, settings, action_id, hitl_response)
    except Exception as exc:
        logger.warning("Failed to upload approval PDF for action '%s': %s", action_id, exc)
        return None

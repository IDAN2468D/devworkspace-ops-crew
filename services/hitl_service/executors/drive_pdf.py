import html
import json
from datetime import UTC, datetime
from typing import Any

import httpx

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.executors.google_workspace import load_google_token
from shared.google_auth import refresh_google_access_token

settings = get_hitl_settings()


def execute_drive_upload_pdf(payload: dict[str, Any]) -> dict[str, Any]:
    filename = str(payload.get("filename") or "DevWorkspace-Report.pdf").strip()
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    title = str(payload.get("title") or filename.removesuffix(".pdf")).strip()
    content = str(payload.get("content") or "").strip()

    access_token = load_google_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        headers = {"Authorization": f"Bearer {access_token}"}
        check = httpx.get(
            "https://www.googleapis.com/drive/v3/about",
            params={"fields": "user"},
            headers=headers,
            timeout=10.0,
        )
        if check.status_code == 401:
            refreshed = refresh_google_access_token(settings.google_user_token_path)
            if refreshed:
                headers = {"Authorization": f"Bearer {refreshed}"}

        now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        html_doc = (
            '<!DOCTYPE html><html dir="rtl" lang="he"><head><meta charset="utf-8"><style>'
            "body{font-family:Arial,sans-serif;direction:rtl;text-align:right;color:#1f2937;padding:24px;line-height:1.6;}"
            "h1{color:#111827;border-bottom:2px solid #2563eb;padding-bottom:8px;}"
            ".meta{color:#6b7280;font-size:12px;}.box{background:#f8fafc;border:1px solid #cbd5e1;border-radius:6px;padding:14px;}"
            f"</style></head><body><h1>{html.escape(title)}</h1>"
            f'<p class="meta">תאריך הפקה: {now_str}</p>'
            f'<div class="box">{html.escape(content).replace(chr(10), "<br>")}</div></body></html>'
        )
        boundary = "BOUNDARY_HITL_PDF_UPLOAD"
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
                "mode": "live",
                "uploaded": True,
                "file_id": data.get("id"),
                "name": data.get("name", filename),
                "url": data.get("webViewLink", ""),
                "rollback_payload": {
                    "reversible": True,
                    "compensating_action": "delete_file",
                    "file_id": data.get("id"),
                },
            }
        finally:
            httpx.delete(f"https://www.googleapis.com/drive/v3/files/{doc_id}", headers=headers, timeout=10.0)

    return {
        "mode": "dry_run",
        "uploaded": True,
        "name": filename,
        "title": title,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "delete_file",
            "file_id": "dry_run_file",
        },
    }

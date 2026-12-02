import base64
import html
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.email_templates import build_styled_email_message
from shared.google_auth import load_google_access_token, refresh_google_access_token

settings = get_hitl_settings()


def _load_google_access_token() -> str | None:
    """Read the saved Google OAuth access_token for live Workspace write execution."""
    return load_google_access_token(settings.google_user_token_path)


def _execute_gmail_draft(payload: dict[str, Any]) -> dict[str, Any]:
    to_addr = payload["to"]
    subject = payload["subject"]
    body = payload.get("body", "")

    access_token = _load_google_access_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        msg = build_styled_email_message(to_addr=to_addr, subject=subject, body=body)
        raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

        resp = httpx.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={"message": {"raw": raw_message}},
            timeout=15.0,
        )
        if resp.status_code == 401:
            refreshed = refresh_google_access_token(settings.google_user_token_path)
            if refreshed:
                resp = httpx.post(
                    "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
                    headers={
                        "Authorization": f"Bearer {refreshed}",
                        "Content-Type": "application/json",
                    },
                    json={"message": {"raw": raw_message}},
                    timeout=15.0,
                )
        resp.raise_for_status()
        data = resp.json()
        return {
            "mode": "live",
            "created_draft": True,
            "draft_id": data.get("id"),
            "to": to_addr,
            "subject": subject,
        }

    return {
        "mode": "dry_run",
        "created_draft": True,
        "to": to_addr,
        "subject": subject,
    }


def _execute_gmail_send(payload: dict[str, Any]) -> dict[str, Any]:
    to_addr = payload["to"]
    subject = payload["subject"]
    body = payload.get("body", "")

    access_token = _load_google_access_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        msg = build_styled_email_message(to_addr=to_addr, subject=subject, body=body)
        raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

        resp = httpx.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={"raw": raw_message},
            timeout=15.0,
        )
        if resp.status_code == 401:
            refreshed = refresh_google_access_token(settings.google_user_token_path)
            if refreshed:
                resp = httpx.post(
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                    headers={
                        "Authorization": f"Bearer {refreshed}",
                        "Content-Type": "application/json",
                    },
                    json={"raw": raw_message},
                    timeout=15.0,
                )
        resp.raise_for_status()
        data = resp.json()
        return {
            "mode": "live",
            "sent_email": True,
            "message_id": data.get("id"),
            "to": to_addr,
            "subject": subject,
        }

    return {
        "mode": "dry_run",
        "sent_email": True,
        "to": to_addr,
        "subject": subject,
    }


def _execute_drive_move(payload: dict[str, Any]) -> dict[str, Any]:
    file_id = payload["file_id"]
    target_folder = payload["target_folder"]

    access_token = _load_google_access_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        headers = {"Authorization": f"Bearer {access_token}"}
        meta_resp = httpx.get(
            f"https://www.googleapis.com/drive/v3/files/{file_id}",
            headers=headers,
            params={"fields": "parents"},
            timeout=15.0,
        )
        if meta_resp.status_code == 401:
            refreshed = refresh_google_access_token(settings.google_user_token_path)
            if refreshed:
                headers = {"Authorization": f"Bearer {refreshed}"}
                meta_resp = httpx.get(
                    f"https://www.googleapis.com/drive/v3/files/{file_id}",
                    headers=headers,
                    params={"fields": "parents"},
                    timeout=15.0,
                )
        meta_resp.raise_for_status()
        previous_parents = ",".join(meta_resp.json().get("parents", []))

        update_params: dict[str, str] = {
            "addParents": target_folder,
            "fields": "id, parents",
        }
        if previous_parents:
            update_params["removeParents"] = previous_parents

        move_resp = httpx.patch(
            f"https://www.googleapis.com/drive/v3/files/{file_id}",
            headers=headers,
            params=update_params,
            timeout=15.0,
        )
        move_resp.raise_for_status()
        data = move_resp.json()
        return {
            "mode": "live",
            "moved": True,
            "file_id": data.get("id", file_id),
            "target_folder": target_folder,
            "parents": data.get("parents", [target_folder]),
        }

    return {
        "mode": "dry_run",
        "moved": True,
        "file_id": file_id,
        "target_folder": target_folder,
    }


def _execute_calendar_event(payload: dict[str, Any]) -> dict[str, Any]:
    summary = payload["summary"]
    start_iso = payload["start_iso"]
    end_iso = payload["end_iso"]
    attendees = payload.get("attendees") or []
    description = payload.get("description", "")

    access_token = _load_google_access_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        event_body: dict[str, Any] = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_iso},
            "end": {"dateTime": end_iso},
        }
        if attendees:
            event_body["attendees"] = [{"email": email} for email in attendees]

        resp = httpx.post(
            "https://www.googleapis.com/calendar/v3/calendars/primary/events",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=event_body,
            timeout=15.0,
        )
        if resp.status_code == 401:
            refreshed = refresh_google_access_token(settings.google_user_token_path)
            if refreshed:
                resp = httpx.post(
                    "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                    headers={
                        "Authorization": f"Bearer {refreshed}",
                        "Content-Type": "application/json",
                    },
                    json=event_body,
                    timeout=15.0,
                )
        resp.raise_for_status()
        data = resp.json()
        return {
            "mode": "live",
            "created_event": True,
            "event_id": data.get("id"),
            "html_link": data.get("htmlLink"),
            "summary": summary,
            "start_iso": start_iso,
            "end_iso": end_iso,
        }

    return {
        "mode": "dry_run",
        "created_event": True,
        "summary": summary,
        "start_iso": start_iso,
        "end_iso": end_iso,
        "attendees": attendees,
    }


def _execute_github_issue(payload: dict[str, Any]) -> dict[str, Any]:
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
        return {"mode": "live", "issue_number": data.get("number"), "url": data.get("html_url")}

    return {"mode": "dry_run", "created_issue": True, "repo": repo, "title": title}


def _execute_github_pr_review(payload: dict[str, Any]) -> dict[str, Any]:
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
        # GitHub returns 422 when trying to APPROVE or REQUEST_CHANGES on your own PR;
        # gracefully fall back to posting the review as a COMMENT.
        if resp.status_code == 422 and effective_event != "COMMENT":
            effective_event = "COMMENT"
            fallback_body = f"*(הערה: GitHub אינו מאפשר `{event}` על PR עצמי — פורסם כ-`COMMENT`)*\n\n{body}"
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
    }


def _execute_drive_upload_pdf(payload: dict[str, Any]) -> dict[str, Any]:
    filename = str(payload.get("filename") or "DevWorkspace-Report.pdf").strip()
    if not filename.lower().endswith(".pdf"):
        filename += ".pdf"
    title = str(payload.get("title") or filename.removesuffix(".pdf")).strip()
    content = str(payload.get("content") or "").strip()

    access_token = _load_google_access_token() if settings.use_real_mcp else None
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
            }
        finally:
            httpx.delete(f"https://www.googleapis.com/drive/v3/files/{doc_id}", headers=headers, timeout=10.0)

    return {"mode": "dry_run", "uploaded": True, "name": filename, "title": title}


WRITE_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "gmail_draft": _execute_gmail_draft,
    "gmail_send": _execute_gmail_send,
    "drive_move": _execute_drive_move,
    "drive_upload_pdf": _execute_drive_upload_pdf,
    "calendar_event_create": _execute_calendar_event,
    "github_issue": _execute_github_issue,
    "github_pr_review": _execute_github_pr_review,
}
ACTION_HANDLERS = WRITE_HANDLERS

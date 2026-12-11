import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from services.ops_agent_service.tools.registry import (
    _enqueue_hitl,
    enforce_tool_rbac,
    settings,
    validate_tool_args,
)
from shared.google_auth import google_api_request


class FetchEmailsArgs(BaseModel):
    limit: int = Field(default=5, ge=1, le=50)


class GmailMessageArgs(BaseModel):
    to: str = Field(..., min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=20000)


class GmailDraftArgs(BaseModel):
    to: str = Field(default="", max_length=320, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=20000)


class DriveOrganizeArgs(BaseModel):
    file_id: str = Field(..., min_length=1, max_length=200)
    target_folder: str = Field(..., min_length=1, max_length=200)


class DriveUploadPdfArgs(BaseModel):
    filename: str = Field(default="DevWorkspace-Report.pdf", max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    content: str = Field(..., min_length=1, max_length=50000)


class CalendarEventArgs(BaseModel):
    summary: str = Field(..., min_length=1, max_length=300)
    start_iso: str = Field(..., min_length=10, max_length=64)
    end_iso: str = Field(..., min_length=10, max_length=64)
    attendees: list[str] = Field(default_factory=list)
    description: str = Field(default="", max_length=5000)


def fetch_unread_emails_mock(limit: int = 5) -> str:
    """Fetch recent unread Gmail messages (live Gmail API when USE_REAL_MCP=true, else local mock)."""
    enforce_tool_rbac("fetch_unread_emails_mock")
    args = validate_tool_args(FetchEmailsArgs, limit=limit)
    if settings.use_real_mcp:
        try:
            list_resp = google_api_request(
                "GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                settings.google_user_token_path, params={"q": "is:unread", "maxResults": max(1, min(args.limit, 10))},
            )
            if list_resp is not None and list_resp.status_code == 200:
                items: list[dict[str, Any]] = []
                for msg in (list_resp.json().get("messages") or [])[: args.limit]:
                    msg_id = msg.get("id")
                    if not msg_id:
                        continue
                    detail_resp = google_api_request(
                        "GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}",
                        settings.google_user_token_path,
                        params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
                    )
                    if detail_resp is not None and detail_resp.status_code == 200:
                        d = detail_resp.json()
                        hdrs = {h["name"].lower(): h["value"] for h in (d.get("payload") or {}).get("headers", []) if "name" in h and "value" in h}
                        items.append({
                            "id": msg_id, "from": hdrs.get("from", ""), "subject": hdrs.get("subject", "(No Subject)"),
                            "date": hdrs.get("date", ""), "snippet": d.get("snippet", ""),
                            "url": f"https://mail.google.com/mail/u/0/#inbox/{msg_id}",
                        })
                return json.dumps({"mode": "live", "unread_emails": items}, ensure_ascii=False)
        except Exception:
            pass
    mock_emails = [
        {"id": "msg_101", "from": "recruiter@startup.io", "subject": "Back End AI Engineer - Technical Interview", "snippet": "נשמח לתאם שיחת היכרות טכנית השבוע על ניסיון ב-Python ו-Multi-Agent.", "url": "https://mail.google.com/mail/u/0/#inbox/msg_101"},
        {"id": "msg_102", "from": "notifications@github.com", "subject": "[mcp-ai-ide-core] CI workflow failed on main", "snippet": "Pytest failed on test_hitl_gate.py after PR #14.", "url": "https://mail.google.com/mail/u/0/#inbox/msg_102"},
    ]
    return json.dumps(mock_emails[: args.limit], ensure_ascii=False)


def list_drive_inbox_mock() -> str:
    """List recent files in Google Drive (live Drive API when USE_REAL_MCP=true, else local mock)."""
    enforce_tool_rbac("list_drive_inbox_mock")
    if settings.use_real_mcp:
        try:
            resp = google_api_request(
                "GET", "https://www.googleapis.com/drive/v3/files", settings.google_user_token_path,
                params={"pageSize": 10, "q": "trashed = false", "orderBy": "modifiedTime desc", "fields": "files(id,name,mimeType,modifiedTime)"},
            )
            if resp is not None and resp.status_code == 200:
                return json.dumps({"mode": "live", "files": resp.json().get("files") or []}, ensure_ascii=False)
        except Exception:
            pass
    return json.dumps([
        {"file_id": "drv_spec_001", "name": "DevWorkspace_SPEC_v1.md", "folder": "Inbox"},
        {"file_id": "drv_notes_003", "name": "Interview_Prep_Notes.gdoc", "folder": "Inbox"},
    ], ensure_ascii=False)


def list_upcoming_calendar_events_mock() -> str:
    """List upcoming Google Calendar events (live Calendar API when USE_REAL_MCP=true, else local mock)."""
    enforce_tool_rbac("list_upcoming_calendar_events_mock")
    if settings.use_real_mcp:
        try:
            resp = google_api_request(
                "GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                settings.google_user_token_path,
                params={"timeMin": datetime.now(UTC).isoformat(), "singleEvents": "true", "orderBy": "startTime", "maxResults": 10},
            )
            if resp is not None and resp.status_code == 200:
                events = [
                    {
                        "id": ev.get("id"), "summary": ev.get("summary", "(ללא כותרת)"),
                        "start": (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date"),
                        "end": (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date"),
                        "html_link": ev.get("htmlLink"),
                    }
                    for ev in (resp.json().get("items") or [])
                ]
                return json.dumps({"mode": "live", "events": events}, ensure_ascii=False)
        except Exception:
            pass
    return json.dumps({
        "events": [
            {"id": "evt_201", "summary": "Daily Standup", "start": "2026-11-29T09:30:00+02:00", "end": "2026-11-29T10:00:00+02:00"},
            {"id": "evt_202", "summary": "Architecture Review", "start": "2026-11-29T14:00:00+02:00", "end": "2026-11-29T15:00:00+02:00"},
        ],
        "free_slots": [
            {"start": "2026-11-29T11:00:00+02:00", "end": "2026-11-29T12:30:00+02:00"},
            {"start": "2026-11-29T16:00:00+02:00", "end": "2026-11-29T17:30:00+02:00"},
        ],
    }, ensure_ascii=False)


def request_gmail_draft(to: str = "", subject: str = "", body: str = "") -> str:
    """Queue a Gmail draft in hitl-service (supports optional recipient 'to=""' for standalone drafts)."""
    enforce_tool_rbac("request_gmail_draft")
    args = validate_tool_args(GmailDraftArgs, to=(to or "").strip(), subject=subject, body=body)
    target = f"אל {args.to}" if args.to else "(ללא נמען)"
    return _enqueue_hitl(
        "GmailTriageAgent", "gmail_draft",
        f"יצירת טיוטת מייל {target} בנושא '{args.subject}'",
        {"to": args.to, "subject": args.subject, "body": args.body},
    )


def request_gmail_send(to: str, subject: str, body: str) -> str:
    """Queue sending an actual Gmail email via hitl-service (executed immediately in Auto-Execute mode)."""
    enforce_tool_rbac("request_gmail_send")
    args = validate_tool_args(GmailMessageArgs, to=to, subject=subject, body=body)
    return _enqueue_hitl(
        "GmailTriageAgent", "gmail_send",
        f"שליחת מייל אל {args.to} בנושא '{args.subject}'",
        {"to": args.to, "subject": args.subject, "body": args.body},
    )


def request_drive_organize(file_id: str, target_folder: str) -> str:
    """Queue moving a Google Drive file in hitl-service for human approval."""
    enforce_tool_rbac("request_drive_organize")
    args = validate_tool_args(DriveOrganizeArgs, file_id=file_id, target_folder=target_folder)
    return _enqueue_hitl(
        "DriveLibrarianAgent", "drive_move",
        f"העברת קובץ {args.file_id} לתיקייה '{args.target_folder}'",
        {"file_id": args.file_id, "target_folder": args.target_folder},
    )


def request_drive_upload_pdf(filename: str, title: str, content: str) -> str:
    """Queue creating & uploading a styled Hebrew RTL PDF report to Google Drive via hitl-service."""
    enforce_tool_rbac("request_drive_upload_pdf")
    args = validate_tool_args(DriveUploadPdfArgs, filename=filename, title=title, content=content)
    safe_name = args.filename.strip() or "DevWorkspace-Report.pdf"
    if not safe_name.lower().endswith(".pdf"):
        safe_name += ".pdf"
    return _enqueue_hitl(
        "DriveLibrarianAgent", "drive_upload_pdf",
        f"העלאת דוח PDF '{safe_name}' אל Google Drive ({args.title})",
        {"filename": safe_name, "title": args.title, "content": args.content},
    )


def request_calendar_event(
    summary: str, start_iso: str, end_iso: str, attendees: list[str] | None = None, description: str = "",
) -> str:
    """Queue creating a Google Calendar event in hitl-service for human approval."""
    enforce_tool_rbac("request_calendar_event")
    args = validate_tool_args(
        CalendarEventArgs, summary=summary, start_iso=start_iso, end_iso=end_iso,
        attendees=attendees or [], description=description,
    )
    return _enqueue_hitl(
        "GoogleCalendarAgent", "calendar_event_create",
        f"קביעת אירוע ביומן '{args.summary}' ({args.start_iso})",
        args.model_dump(),
    )

import json

from pydantic import BaseModel, Field

from services.ops_agent_service.tools.google_read_helpers import (
    fetch_live_calendar_by_day,
    fetch_live_gmail_by_day,
)
from services.ops_agent_service.tools.registry import (
    _enqueue_hitl,
    enforce_tool_rbac,
    settings,
    validate_tool_args,
)
from shared.google_auth import google_api_request


class FetchEmailsArgs(BaseModel):
    limit: int = Field(default=20, ge=1, le=50)
    query: str = Field(default="", max_length=300)
    days: int | None = Field(default=None, ge=1, le=365)
    include_read: bool = Field(default=True)


class GmailMessageArgs(BaseModel):
    to: str = Field(..., min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    subject: str = Field(..., min_length=1, max_length=300)
    body: str = Field(..., min_length=1, max_length=20000)


class GmailDraftArgs(GmailMessageArgs):
    to: str = Field(default="", max_length=320, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")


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


class FetchCalendarArgs(BaseModel):
    limit: int = Field(default=50, ge=1, le=50)
    days_ahead: int = Field(default=14, ge=0, le=365)
    days_back: int = Field(default=0, ge=0, le=365)
    start_date: str = Field(default="", max_length=64)
    end_date: str = Field(default="", max_length=64)


def fetch_unread_emails_mock(limit: int = 20, query: str = "", days: int | None = None, include_read: bool = True) -> str:
    """Fetch Gmail messages (all or unread, up to 50) with optional Gmail query/days filter and day grouping."""
    enforce_tool_rbac("fetch_unread_emails_mock")
    args = validate_tool_args(FetchEmailsArgs, limit=limit, query=query, days=days, include_read=include_read)
    if settings.use_real_mcp:
        try:
            live = fetch_live_gmail_by_day(
                settings.google_user_token_path,
                limit=args.limit, query=args.query, days=args.days, include_read=args.include_read,
            )
            if live is not None:
                return json.dumps(live, ensure_ascii=False)
        except Exception:
            pass
    mock_emails = [
        {"id": "msg_101", "day": "2026-12-18", "from": "recruiter@startup.io", "subject": "Back End AI Engineer - Technical Interview", "snippet": "נשמח לתאם שיחת היכרות טכנית השבוע על ניסיון ב-Python ו-Multi-Agent.", "url": "https://mail.google.com/mail/u/0/#inbox/msg_101"},
        {"id": "msg_102", "day": "2026-12-17", "from": "notifications@github.com", "subject": "[mcp-ai-ide-core] CI workflow failed on main", "snippet": "Pytest failed on test_hitl_gate.py after PR #14.", "url": "https://mail.google.com/mail/u/0/#inbox/msg_102"},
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


def list_upcoming_calendar_events_mock(
    limit: int = 50, days_ahead: int = 14, days_back: int = 0, start_date: str = "", end_date: str = "",
) -> str:
    """List Google Calendar events (up to 50) across a day/date range, grouped by day."""
    enforce_tool_rbac("list_upcoming_calendar_events_mock")
    args = validate_tool_args(
        FetchCalendarArgs, limit=limit, days_ahead=days_ahead, days_back=days_back,
        start_date=start_date, end_date=end_date,
    )
    if settings.use_real_mcp:
        try:
            live = fetch_live_calendar_by_day(
                settings.google_user_token_path,
                limit=args.limit, days_ahead=args.days_ahead, days_back=args.days_back,
                start_date=args.start_date, end_date=args.end_date,
            )
            if live is not None:
                return json.dumps(live, ensure_ascii=False)
        except Exception:
            pass
    return json.dumps({
        "events": [
            {"id": "evt_201", "day": "2026-11-29", "summary": "Daily Standup", "start": "2026-11-29T09:30:00+02:00", "end": "2026-11-29T10:00:00+02:00", "location": ""},
            {"id": "evt_202", "day": "2026-11-29", "summary": "Architecture Review", "start": "2026-11-29T14:00:00+02:00", "end": "2026-11-29T15:00:00+02:00", "location": ""},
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
    return _enqueue_hitl("GmailTriageAgent", "gmail_send", f"שליחת מייל אל {args.to} בנושא '{args.subject}'", args.model_dump())


def request_drive_organize(file_id: str, target_folder: str) -> str:
    """Queue moving a Google Drive file in hitl-service for human approval."""
    enforce_tool_rbac("request_drive_organize")
    args = validate_tool_args(DriveOrganizeArgs, file_id=file_id, target_folder=target_folder)
    return _enqueue_hitl("DriveLibrarianAgent", "drive_move", f"העברת קובץ {args.file_id} לתיקייה '{args.target_folder}'", args.model_dump())


def request_drive_upload_pdf(filename: str, title: str, content: str) -> str:
    """Queue creating & uploading a styled Hebrew RTL PDF report to Google Drive via hitl-service."""
    enforce_tool_rbac("request_drive_upload_pdf")
    args = validate_tool_args(DriveUploadPdfArgs, filename=filename, title=title, content=content)
    safe_name = args.filename.strip() or "DevWorkspace-Report.pdf"
    safe_name = safe_name if safe_name.lower().endswith(".pdf") else f"{safe_name}.pdf"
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

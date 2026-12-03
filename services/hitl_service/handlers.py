from collections.abc import Callable
from typing import Any

import httpx

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.executors.drive_pdf import (
    execute_drive_upload_pdf as _execute_drive_upload_pdf,
)
from services.hitl_service.executors.github import (
    execute_github_issue as _execute_github_issue,
)
from services.hitl_service.executors.github import (
    execute_github_pr_review as _execute_github_pr_review,
)
from services.hitl_service.executors.google_workspace import (
    execute_calendar_event as _execute_calendar_event,
)
from services.hitl_service.executors.google_workspace import (
    execute_drive_move as _execute_drive_move,
)
from services.hitl_service.executors.google_workspace import (
    execute_gmail_draft as _execute_gmail_draft,
)
from services.hitl_service.executors.google_workspace import (
    execute_gmail_send as _execute_gmail_send,
)
from services.hitl_service.executors.google_workspace import (
    load_google_token as _load_google_access_token,
)
from services.hitl_service.executors.preview import build_dry_run_preview

settings = get_hitl_settings()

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

__all__ = [
    "ACTION_HANDLERS",
    "WRITE_HANDLERS",
    "_execute_calendar_event",
    "_execute_drive_move",
    "_execute_drive_upload_pdf",
    "_execute_github_issue",
    "_execute_github_pr_review",
    "_execute_gmail_draft",
    "_execute_gmail_send",
    "_load_google_access_token",
    "build_dry_run_preview",
    "httpx",
    "settings",
]

from datetime import datetime
from typing import Any


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _preview_email(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    to_raw = payload.get("to")
    recipients = to_raw if isinstance(to_raw, list) else ([str(to_raw)] if to_raw else [])
    subject = str(payload.get("subject") or "")
    body = str(payload.get("body") or "")
    excerpt = body[:200] + ("..." if len(body) > 200 else "")
    verb = "Send email" if action_type == "gmail_send" else "Create draft"
    return {
        "kind": "email",
        "action_type": action_type,
        "recipients": recipients,
        "subject": subject,
        "body_preview": excerpt,
        "body_length": len(body),
        "summary_line": f"{verb} to {', '.join(recipients) or 'unknown'} | Subject: {subject}",
    }


def _preview_calendar(payload: dict[str, Any]) -> dict[str, Any]:
    start_iso = str(payload.get("start_iso") or "")
    end_iso = str(payload.get("end_iso") or "")
    start_dt = _parse_iso(start_iso)
    end_dt = _parse_iso(end_iso)
    existing_events = payload.get("existing_events") or []

    conflicts: list[str] = []
    if start_dt and end_dt:
        if end_dt <= start_dt:
            conflicts.append("end_iso must be after start_iso")
        for ev in existing_events:
            if not isinstance(ev, dict):
                continue
            ev_start = _parse_iso(ev.get("start_iso"))
            ev_end = _parse_iso(ev.get("end_iso"))
            if ev_start and ev_end and start_dt < ev_end and end_dt > ev_start:
                conflicts.append(str(ev.get("summary") or "Conflicting event"))

    summary = str(payload.get("summary") or "Untitled event")
    attendees = list(payload.get("attendees") or [])
    return {
        "kind": "calendar",
        "action_type": "calendar_event_create",
        "summary": summary,
        "start_iso": start_iso,
        "end_iso": end_iso,
        "attendees": attendees,
        "conflict_check": {
            "checked": True,
            "has_conflict": bool(conflicts),
            "conflicts": conflicts,
        },
        "summary_line": f"Schedule '{summary}' ({start_iso} -> {end_iso})",
    }


def _preview_github(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    repo = str(payload.get("repo") or "")
    body = str(payload.get("body") or "")
    diff_lines = payload.get("diff") or body
    diff_preview = str(diff_lines)[:240]
    if action_type == "github_pr_review":
        pr_number = payload.get("pr_number")
        event = str(payload.get("event", "COMMENT")).upper()
        return {
            "kind": "github_pr_review",
            "action_type": action_type,
            "repo": repo,
            "pr_number": pr_number,
            "event": event,
            "diff_preview": diff_preview,
            "summary_line": f"PR #{pr_number} on {repo} ({event})",
        }
    title = str(payload.get("title") or "")
    return {
        "kind": "github_issue",
        "action_type": action_type,
        "repo": repo,
        "title": title,
        "diff_preview": diff_preview,
        "summary_line": f"Open issue '{title}' in {repo}",
    }


def _preview_drive(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    if action_type == "drive_move":
        file_id = str(payload.get("file_id") or "")
        target_folder = str(payload.get("target_folder") or "")
        return {
            "kind": "drive",
            "action_type": action_type,
            "file_id": file_id,
            "target_folder": target_folder,
            "summary_line": f"Move Drive file '{file_id}' -> folder '{target_folder}'",
        }
    filename = str(payload.get("filename") or "DevWorkspace-Report.pdf")
    title = str(payload.get("title") or filename)
    return {
        "kind": "drive",
        "action_type": action_type,
        "filename": filename,
        "title": title,
        "summary_line": f"Upload PDF '{filename}' to Google Drive",
    }


def build_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a transparent, human-readable dry-run preview before approval."""
    if action_type in ("gmail_draft", "gmail_send"):
        return _preview_email(action_type, payload)
    if action_type == "calendar_event_create":
        return _preview_calendar(payload)
    if action_type in ("github_issue", "github_pr_review"):
        return _preview_github(action_type, payload)
    if action_type in ("drive_move", "drive_upload_pdf"):
        return _preview_drive(action_type, payload)
    if action_type in ("pc_file_organize", "pc_app_launch", "pc_powershell_run"):
        from services.hitl_service.handlers_phase18 import build_phase18_dry_run_preview

        return build_phase18_dry_run_preview(action_type, payload)
    if action_type == "webhook_dlq_replay":
        from services.hitl_service.handlers_phase19 import build_phase19_dry_run_preview

        return build_phase19_dry_run_preview(action_type, payload)
    if action_type == "memory_forget_fact":
        from services.hitl_service.handlers_phase21 import build_phase21_dry_run_preview

        return build_phase21_dry_run_preview(action_type, payload)
    if action_type == "pc_gui_action":
        from services.hitl_service.handlers_phase22 import build_phase22_dry_run_preview

        return build_phase22_dry_run_preview(action_type, payload)

    keys = sorted(str(k) for k in payload.keys())
    return {
        "kind": "generic",
        "action_type": action_type,
        "payload_keys": keys,
        "diff_preview": str(payload.get("diff") or payload.get("command") or "")[:240],
        "summary_line": f"Execute '{action_type}' with keys: {', '.join(keys) or 'none'}",
    }

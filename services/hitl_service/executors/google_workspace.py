from typing import Any

import httpx

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.executors.gmail import (
    execute_gmail_draft,
    execute_gmail_send,
    load_google_token,
    post_google_json,
)
from shared.google_auth import refresh_google_access_token

settings = get_hitl_settings()


def execute_drive_move(payload: dict[str, Any]) -> dict[str, Any]:
    file_id = payload["file_id"]
    target_folder = payload["target_folder"]

    access_token = load_google_token() if settings.use_real_mcp else None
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
        prev_list = meta_resp.json().get("parents", [])
        previous_parents = ",".join(prev_list)

        update_params: dict[str, str] = {"addParents": target_folder, "fields": "id, parents"}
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
            "rollback_payload": {
                "reversible": True,
                "compensating_action": "restore_parents",
                "file_id": data.get("id", file_id),
                "previous_parents": prev_list,
            },
        }

    return {
        "mode": "dry_run",
        "moved": True,
        "file_id": file_id,
        "target_folder": target_folder,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "restore_parents",
            "file_id": file_id,
            "previous_parents": [],
        },
    }


def execute_calendar_event(payload: dict[str, Any]) -> dict[str, Any]:
    summary = payload["summary"]
    start_iso = payload["start_iso"]
    end_iso = payload["end_iso"]
    attendees = payload.get("attendees") or []
    description = payload.get("description", "")

    access_token = load_google_token() if settings.use_real_mcp else None
    if settings.use_real_mcp and access_token:
        event_body: dict[str, Any] = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_iso},
            "end": {"dateTime": end_iso},
        }
        if attendees:
            event_body["attendees"] = [{"email": email} for email in attendees]
        data = post_google_json(
            "https://www.googleapis.com/calendar/v3/calendars/primary/events",
            event_body,
            access_token,
        )
        event_id = data.get("id")
        return {
            "mode": "live",
            "created_event": True,
            "event_id": event_id,
            "html_link": data.get("htmlLink"),
            "summary": summary,
            "start_iso": start_iso,
            "end_iso": end_iso,
            "rollback_payload": {
                "reversible": True,
                "compensating_action": "cancel_event",
                "event_id": event_id,
            },
        }

    return {
        "mode": "dry_run",
        "created_event": True,
        "summary": summary,
        "start_iso": start_iso,
        "end_iso": end_iso,
        "attendees": attendees,
        "rollback_payload": {
            "reversible": True,
            "compensating_action": "cancel_event",
            "event_id": "dry_run_event",
        },
    }


__all__ = [
    "execute_calendar_event",
    "execute_drive_move",
    "execute_gmail_draft",
    "execute_gmail_send",
    "load_google_token",
]

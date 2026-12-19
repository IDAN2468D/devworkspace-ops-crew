"""Live Gmail & Google Calendar multi-day query and day-grouping helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

from shared.google_auth import google_api_request


def fetch_live_gmail_by_day(
    token_path: str,
    *,
    limit: int = 20,
    query: str = "",
    days: int | None = None,
    include_read: bool = True,
) -> dict[str, Any] | None:
    """Fetch Gmail messages (up to 50) with optional query/days filter and group by YYYY-MM-DD."""
    q_parts = [query.strip()] if query.strip() else ([] if include_read else ["is:unread"])
    if days is not None:
        q_parts.append(f"newer_than:{days}d")
    q = " ".join(q_parts)
    params: dict[str, Any] = {"maxResults": limit, **({"q": q} if q else {})}
    list_resp = google_api_request(
        "GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages", token_path, params=params,
    )
    if list_resp is None or list_resp.status_code != 200:
        return None
    items: list[dict[str, Any]] = []
    by_day: dict[str, list[dict[str, Any]]] = {}
    for msg in (list_resp.json().get("messages") or [])[:limit]:
        msg_id = msg.get("id")
        if not msg_id:
            continue
        detail = google_api_request(
            "GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}",
            token_path, params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
        )
        if detail is None or detail.status_code != 200:
            continue
        d = detail.json()
        hdrs = {h["name"].lower(): h["value"] for h in (d.get("payload") or {}).get("headers", []) if "name" in h and "value" in h}
        raw_date = hdrs.get("date", "")
        try:
            day_key = parsedate_to_datetime(raw_date).strftime("%Y-%m-%d")
        except Exception:
            day_key = "unknown"
        entry = {
            "id": msg_id, "day": day_key, "from": hdrs.get("from", ""),
            "subject": hdrs.get("subject", "(No Subject)"), "date": raw_date,
            "snippet": d.get("snippet", ""), "url": f"https://mail.google.com/mail/u/0/#inbox/{msg_id}",
        }
        items.append(entry)
        by_day.setdefault(day_key, []).append(entry)
    return {"mode": "live", "query": q or "all", "count": len(items), "by_day": by_day, "unread_emails": items}


def _to_iso_bound(raw: str, *, end_of_day: bool = False) -> str:
    clean = raw.strip()
    if len(clean) == 10 and clean[4] == "-" and clean[7] == "-":
        return f"{clean}T23:59:59Z" if end_of_day else f"{clean}T00:00:00Z"
    return clean


def fetch_live_calendar_by_day(
    token_path: str,
    *,
    limit: int = 50,
    days_ahead: int = 14,
    days_back: int = 0,
    start_date: str = "",
    end_date: str = "",
) -> dict[str, Any] | None:
    """Fetch up to 50 Google Calendar events across a date/day range and group by YYYY-MM-DD."""
    now = datetime.now(UTC)
    time_min = _to_iso_bound(start_date, end_of_day=False) if start_date.strip() else (now - timedelta(days=days_back)).isoformat()
    time_max = _to_iso_bound(end_date, end_of_day=True) if end_date.strip() else (now + timedelta(days=days_ahead)).isoformat()
    resp = google_api_request(
        "GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events", token_path,
        params={"timeMin": time_min, "timeMax": time_max, "singleEvents": "true", "orderBy": "startTime", "maxResults": limit},
    )
    if resp is None or resp.status_code != 200:
        return None
    events: list[dict[str, Any]] = []
    by_day: dict[str, list[dict[str, Any]]] = {}
    for ev in (resp.json().get("items") or [])[:limit]:
        start_val = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
        end_val = (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date") or ""
        day_key = start_val[:10] if len(start_val) >= 10 else "unknown"
        entry = {
            "id": ev.get("id"), "day": day_key, "summary": ev.get("summary", "(ללא כותרת)"),
            "start": start_val, "end": end_val, "location": ev.get("location", ""), "html_link": ev.get("htmlLink"),
        }
        events.append(entry)
        by_day.setdefault(day_key, []).append(entry)
    return {
        "mode": "live", "time_min": time_min, "time_max": time_max,
        "count": len(events), "by_day": by_day, "events": events,
    }

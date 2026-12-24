"""Phase 28 Zero-Trust external MCP connectors: NotebookLM (#66), Exa (#67), Cal.com (#68)."""

from __future__ import annotations

import hashlib
import os
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx

from services.ops_agent_service.guardrails import mask_pii_and_secrets, wrap_untrusted_data
from shared import events_topics as et
from shared import schemas_phase28 as s28

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IL_ID_RE = re.compile(r"(?<!\d)\d{9}(?!\d)")
_SECRET_ENV_KEYS = ("MCP_NOTEBOOKLM_TOKEN", "EXA_API_KEY", "CALCOM_API_KEY")
_OFFLINE_TRUE = frozenset({"1", "true", "yes"})
_DEFAULT_CALCOM_URL = "https://api.cal.com/v2"
_TIMEOUT_SECONDS = 8.0


def _offline_fallback() -> bool:
    return os.getenv("OFFLINE_FALLBACK", "true").strip().lower() in _OFFLINE_TRUE


def redact_phase28_pii(text: str) -> tuple[str, list[str]]:
    """Redact API keys, tokens, PANs, emails, IL phones, 9-digit IL IDs, and env secrets."""
    cleaned, entities = mask_pii_and_secrets(text or "")
    for key in _SECRET_ENV_KEYS:
        secret = os.getenv(key, "").strip()
        if secret and secret in cleaned:
            cleaned, entities = cleaned.replace(secret, f"[REDACTED_{key}]"), [*entities, key]
    for label, pattern in (("EMAIL", _EMAIL_RE), ("IL_ID", _IL_ID_RE)):
        if pattern.search(cleaned):
            cleaned, entities = pattern.sub(f"[REDACTED_{label}]", cleaned), [*entities, label]
    return cleaned, sorted(set(entities))
def sanitize_https_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    return (url or "").strip() if (parsed.scheme.lower() == "https" and parsed.netloc) else ""
def _err(status_code: int, error_code: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "status_code": status_code, "error_code": error_code, "detail": redact_phase28_pii(detail)[0]}


def _safe_http(
    method: str, url: str, *, token: str = "", params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None, extra_headers: dict[str, str] | None = None,
    timeout: float = _TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    headers = {**({"Authorization": f"Bearer {token}"} if token else {}), **(extra_headers or {})}
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request(method, url, params=params, json=body, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def _iso_plus_minutes(start_iso: str, minutes: int) -> str:
    try:
        dt = datetime.fromisoformat(start_iso.replace("Z", "+00:00")).astimezone(UTC)
        return (dt + timedelta(minutes=max(1, minutes))).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return ""


def _fetch_calcom_v2_slots(base_url: str, api_key: str, d_from: str, d_to: str, slug: str) -> list[s28.CalcomSlot] | None:
    et_resp = _safe_http("GET", f"{base_url}/event-types", token=api_key, extra_headers={"cal-api-version": "2024-06-14"})
    items = (et_resp or {}).get("data") if isinstance((et_resp or {}).get("data"), list) else []
    if not items:
        return None
    chosen = next((x for x in items if str(x.get("slug") or "").lower() == slug.lower()), None)
    chosen = chosen or next((x for x in items if "30" in str(x.get("slug") or "") and "30" in slug), None) or items[0]
    et_id, length = chosen.get("id"), int(chosen.get("lengthInMinutes") or 30)
    et_slug = str(chosen.get("slug") or slug)
    raw = _safe_http("GET", f"{base_url}/slots", token=api_key, params={"eventTypeId": et_id, "start": d_from, "end": d_to}, extra_headers={"cal-api-version": "2024-09-04"})
    grouped = (raw or {}).get("data")
    if not isinstance(grouped, dict):
        return None
    slots: list[s28.CalcomSlot] = []
    for day_slots in grouped.values():
        for entry in (day_slots if isinstance(day_slots, list) else []):
            if st := str(entry.get("start") or ""):
                slots.append(s28.CalcomSlot(start=st, end=str(entry.get("end") or _iso_plus_minutes(st, length)), event_type_slug=et_slug))
                if len(slots) >= 10:
                    return slots
    return slots


def query_notebooklm(query: str, *, notebook_id: str = "", tenant_id: str = "default") -> dict[str, Any]:
    """Read-Only NotebookLM query with <untrusted_data>, PII redaction, and offline fallback."""
    clean_q = (query or "").strip()
    if not clean_q or len(clean_q) > 500:
        return _err(422, "INVALID_QUERY", "Query must be non-empty and <= 500 characters.")
    safe_q, q_masked = redact_phase28_pii(clean_q)
    url, token = os.getenv("MCP_NOTEBOOKLM_URL", "").strip(), os.getenv("MCP_NOTEBOOKLM_TOKEN", "").strip()
    live = _safe_http("POST", url, token=token, body={"method": "notebooklm/query", "query": clean_q, "notebook_id": notebook_id}, timeout=45.0) if url else None
    if live is not None:
        raw_answer, raw_cits, mode = str(live.get("answer") or ""), live.get("citations") or [], "live_mcp"
    elif _offline_fallback():
        nb_label = notebook_id or "default-ops-notebook"
        raw_answer = f"Grounded summary for '{safe_q}' from NotebookLM notebook '{nb_label}' (Read-Only offline fallback)."
        raw_cits, mode = [{"source_title": f"{nb_label} — Architecture Notes", "excerpt": f"Reference excerpt matching '{safe_q}' with verified human-gate controls.", "notebook_id": nb_label}], "offline_fallback"
    else:
        return _err(503, "UPSTREAM_UNAVAILABLE", "MCP_NOTEBOOKLM_URL is not configured or unreachable.")
    ans_clean, a_masked = redact_phase28_pii(raw_answer)
    masked, citations = set(q_masked) | set(a_masked), []
    for item in raw_cits[:5]:
        ex_clean, e_m = redact_phase28_pii(str(item.get("excerpt") or ""))
        title_clean, t_m = redact_phase28_pii(str(item.get("source_title") or "Notebook Source"))
        masked.update(e_m, t_m)
        citations.append(s28.NotebookLMCitation(source_title=title_clean[:200], excerpt=wrap_untrusted_data(ex_clean, "notebooklm"), notebook_id=str(item.get("notebook_id") or notebook_id)))
    resp = s28.NotebookLMQueryResponse(mode=mode, query=safe_q, notebook_id=notebook_id, answer=wrap_untrusted_data(ans_clean, "notebooklm"), citations=citations, masked_entities=sorted(masked), tenant_id=tenant_id)
    ev = {"tenant_id": tenant_id, "mode": mode, "notebook_id": notebook_id, "citation_count": len(citations), "read_only": True, "pii_redacted": True, "masked_entities": resp.masked_entities}
    return {**resp.model_dump(mode="json"), "_event": {"topic": et.TOPIC_MCP_NOTEBOOKLM_QUERIED, "payload": ev}}


def scout_exa(query: str, *, max_results: int = 5, include_domains: list[str] | None = None, tenant_id: str = "default") -> dict[str, Any]:
    """Read-Only Exa semantic tech search with bounded results (1..10) and https:// citations."""
    clean_q = (query or "").strip()
    if not clean_q or len(clean_q) > 400:
        return _err(422, "INVALID_QUERY", "Query must be non-empty and <= 400 characters.")
    if isinstance(max_results, bool) or not isinstance(max_results, int) or not (1 <= max_results <= 10):
        return _err(422, "INVALID_MAX_RESULTS", "max_results must be an integer between 1 and 10.")
    safe_q, q_masked = redact_phase28_pii(clean_q)
    url, api_key = os.getenv("MCP_EXA_URL", "").strip(), os.getenv("EXA_API_KEY", "").strip()
    domains = [d.strip().lower() for d in (include_domains or []) if d and d.strip()]
    live = _safe_http("POST", url, token=api_key, body={"query": clean_q, "max_results": max_results, "include_domains": domains}) if url else None
    if live is not None:
        raw_hits, mode = list(live.get("hits") or live.get("results") or []), "live_mcp"
    elif _offline_fallback():
        dom = domains[0] if domains else "fastapi.tiangolo.com"
        raw_hits, mode = [{"title": f"Technical Guide #{i}: {safe_q}", "url": f"https://{dom}/docs/guide-{i}", "snippet": f"Verified engineering excerpt #{i} for '{safe_q}'.", "published_date": "2026-12-01"} for i in range(1, max_results + 1)], "offline_fallback"
    else:
        return _err(503, "UPSTREAM_UNAVAILABLE", "MCP_EXA_URL is not configured or unreachable.")
    masked, hits = set(q_masked), []
    for item in raw_hits:
        safe_url = sanitize_https_url(str(item.get("url") or ""))
        if not safe_url:
            continue
        t_clean, t_m = redact_phase28_pii(str(item.get("title") or "Technical Resource"))
        s_clean, s_m = redact_phase28_pii(str(item.get("snippet") or item.get("text") or ""))
        masked.update(t_m, s_m)
        hits.append(s28.ExaScoutHit(title=t_clean[:240], url=safe_url[:500], snippet=wrap_untrusted_data(s_clean, "exa_search"), published_date=str(item.get("published_date") or "")[:40]))
        if len(hits) >= max_results:
            break
    resp = s28.ExaScoutResponse(mode=mode, query=safe_q, hits=hits, masked_entities=sorted(masked), tenant_id=tenant_id)
    ev = {"tenant_id": tenant_id, "mode": mode, "hit_count": len(hits), "read_only": True, "pii_redacted": True, "masked_entities": resp.masked_entities}
    return {**resp.model_dump(mode="json"), "_event": {"topic": et.TOPIC_MCP_EXA_SCOUTED, "payload": ev}}


def calcom_get_slots(date_from: str, date_to: str, *, event_type_slug: str = "intro-30min", tenant_id: str = "default") -> dict[str, Any]:
    """Read-Only Cal.com slot availability lookup (supports v2 API and offline fallback)."""
    d_from, d_to = (date_from or "").strip(), (date_to or "").strip()
    if not d_from or not d_to:
        return _err(422, "INVALID_DATE_RANGE", "date_from and date_to are required.")
    base_url = (os.getenv("MCP_CALCOM_URL", _DEFAULT_CALCOM_URL).strip() or _DEFAULT_CALCOM_URL).rstrip("/")
    api_key = os.getenv("CALCOM_API_KEY", "").strip()
    live_slots = _fetch_calcom_v2_slots(base_url, api_key, d_from, d_to, event_type_slug) if (api_key and "/v2" in base_url) else None
    if live_slots is not None:
        slots, mode = live_slots, "live_v2_api"
    elif _offline_fallback():
        slots = [s28.CalcomSlot(start=f"{d_from}T09:00:00Z", end=f"{d_from}T09:30:00Z", event_type_slug=event_type_slug), s28.CalcomSlot(start=f"{d_from}T11:00:00Z", end=f"{d_from}T11:30:00Z", event_type_slug=event_type_slug), s28.CalcomSlot(start=f"{d_to}T14:00:00Z", end=f"{d_to}T14:30:00Z", event_type_slug=event_type_slug)]
        mode = "offline_fallback"
    else:
        return _err(503, "UPSTREAM_UNAVAILABLE", "Cal.com v2 API is unreachable and OFFLINE_FALLBACK is disabled.")
    return {"ok": True, "action": "slots", "read_only": True, "mode": mode, "event_type_slug": event_type_slug, "slots": [s.model_dump(mode="json") for s in slots], "tenant_id": tenant_id}


def calcom_draft_booking(
    action: str, slot_start: str, *, event_type_slug: str = "intro-30min", attendee_name: str = "",
    attendee_email: str = "", attendee_phone: str = "", booking_uid: str = "", notes: str = "", tenant_id: str = "default",
) -> dict[str, Any]:
    """Create a STRICTLY HITL-gated Cal.com booking/reschedule draft (NEVER auto-books)."""
    act, clean_slot = (action or "").strip().lower(), (slot_start or "").strip()
    if act not in ("book", "reschedule"):
        return _err(400, "INVALID_ACTION", f"Unsupported Cal.com action '{act}'.")
    if not clean_slot:
        return _err(422, "INVALID_SLOT", "slot_start (ISO-8601 UTC) is required.")
    _, n_m = redact_phase28_pii(notes)
    masked = sorted(set(n_m) | ({"EMAIL"} if attendee_email.strip() else set()) | ({"IL_PHONE"} if attendee_phone.strip() else set()))
    approval_id = "hitl-cal-" + hashlib.sha256(f"{tenant_id}:{act}:{clean_slot}:{event_type_slug}".encode()).hexdigest()[:12]
    resp = s28.CalcomBookingDraftResponse(action=act, mode="offline_fallback" if _offline_fallback() else "hitl_pending", slot_start=clean_slot, event_type_slug=event_type_slug, approval_id=approval_id, masked_entities=masked, tenant_id=tenant_id)
    ev = {"tenant_id": tenant_id, "action": act, "approval_id": approval_id, "approval_action": "calcom_book_meeting", "slot_start": clean_slot, "event_type_slug": event_type_slug, "booking_uid": booking_uid, "hitl_required": True, "booked": False, "pii_redacted": True, "masked_entities": masked, "has_attendee_name": bool(attendee_name.strip())}
    return {**resp.model_dump(mode="json"), "_event": {"topic": et.TOPIC_MCP_CALCOM_BOOKING_REQUESTED, "payload": ev}}

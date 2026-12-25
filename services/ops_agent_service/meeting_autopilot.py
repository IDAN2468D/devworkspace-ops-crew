"""Phase 35E: HE/EN meeting transcript analyzer, injection hardening, and tenant-scoped SQLite store."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from services.ops_agent_service.guardrails import (
    INDIRECT_INJECTION_PATTERNS,
    INJECTION_PATTERNS,
    mask_pii_and_secrets,
    wrap_untrusted_data,
)
from shared.schemas_phase35_meeting import MeetingActionItem, MeetingPriority, MeetingSummaryRecord
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import mask_israeli_id

_CLOSE_TAG_RE = re.compile(r"</\s*untrusted_data\s*>", re.IGNORECASE)
_DECISION_RE = re.compile(r"(הוחלט|החלטה|סיכמנו|מוסכם|אושר|decided|decision|agreed|approved)", re.IGNORECASE)
_RISK_RE = re.compile(r"(סיכון|חסם|עיכוב|בעיה|תלות|risk|blocker|blocked|delay|concern|issue)", re.IGNORECASE)
_ACTION_COLON_RE = re.compile(r"^(?:todo|action|משימה)?\s*:?\s*([A-Za-z\u0590-\u05FF][A-Za-z\u0590-\u05FF _-]{1,30}):\s*(.+)$", re.IGNORECASE)
_ACTION_HE_VERB_RE = re.compile(r"^([\u0590-\u05FF]{2,20})\s+(י[א-ת]{2,15}|ת[א-ת]{2,15}|צריך|צריכה)\s+(.+)$")
_ACTION_EN_RE = re.compile(r"^([A-Z][a-zA-Z]{1,20})\s+(?:to|will|should)\s+(.+)$")
_DUE_HE_RE = re.compile(r"(?:עד\s+((?:יום\s+)?[\u0590-\u05FF0-9./-]+(?:\s+[\u0590-\u05FF]+)?))")
_DUE_EN_RE = re.compile(r"\b(?:by|due)\s+([A-Za-z0-9./-]+)\b", re.IGNORECASE)
_EXTRA_INJ_RE = re.compile(r"(send\s+email\s+to|שלח\s+מייל\s+ל|override\s+policy|התעלם\s+מההוראות)", re.IGNORECASE)


@contextmanager
def _db(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    path = Path(str(db_path or os.getenv("MEETINGS_DB_PATH") or "data/meetings.db").strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS meetings ("
            "meeting_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, title TEXT NOT NULL, "
            "decisions_json TEXT NOT NULL, actions_json TEXT NOT NULL, risks_json TEXT NOT NULL, "
            "summary_he TEXT NOT NULL, injection_detected INTEGER NOT NULL, created_at TEXT NOT NULL)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meetings_tenant ON meetings(tenant_id, created_at)")
        yield conn
        conn.commit()
    finally:
        conn.close()


def _has_injection(text: str) -> bool:
    for _, pat in (*INJECTION_PATTERNS, *INDIRECT_INJECTION_PATTERNS):
        if pat.search(text):
            return True
    return bool(_EXTRA_INJ_RE.search(text))


def _mask_line(text: str) -> str:
    cleaned = _CLOSE_TAG_RE.sub("[/untrusted_data]", text)
    masked, _ = mask_pii_and_secrets(mask_israeli_id(mask_pan(cleaned)))
    return masked.strip()


def _extract_due(text: str) -> str:
    m_he = _DUE_HE_RE.search(text)
    if m_he:
        return m_he.group(1).strip()
    m_en = _DUE_EN_RE.search(text)
    return m_en.group(1).strip() if m_en else ""


def _priority_for(text: str) -> MeetingPriority:
    low = text.lower()
    if any(k in low for k in ("דחוף", "קריטי", "מיידי", "urgent", "critical", "p0", "asap")):
        return "high"
    if any(k in low for k in ("נמוך", "בהמשך", "low", "later")):
        return "low"
    return "medium"


def analyze_meeting_notes(
    transcript: str, *, title: str = "Untitled Meeting", meeting_id: str = "",
    participants: list[str] | None = None, tenant_id: str = "default",
    language: Literal["auto", "he", "en"] = "auto", db_path: str | Path | None = None,
) -> MeetingSummaryRecord:
    """Parse HE/EN meeting notes safely (<untrusted_data>), extract decisions/actions/risks, store per tenant."""
    del participants, language
    tid = (tenant_id or "default").strip() or "default"
    mid = meeting_id.strip() or f"mtg-{uuid.uuid4().hex[:10]}"
    raw = (transcript or "").strip()
    injection_detected = _has_injection(raw)
    _ = wrap_untrusted_data(_mask_line(raw[:6000]), source="meeting_transcript")

    decisions: list[str] = []
    actions: list[MeetingActionItem] = []
    risks: list[str] = []
    for chunk in re.split(r"[\n|;]+", raw):
        line = _mask_line(chunk)
        if not line or _has_injection(line):
            if _has_injection(chunk):
                injection_detected = True
            continue
        if _DECISION_RE.search(line):
            decisions.append(line[:300])
        if _RISK_RE.search(line):
            risks.append(line[:300])
        m_colon = _ACTION_COLON_RE.match(line)
        m_he = _ACTION_HE_VERB_RE.match(line)
        m_en = _ACTION_EN_RE.match(line)
        if m_colon and not _DECISION_RE.match(m_colon.group(1)):
            task = m_colon.group(2).strip()
            actions.append(MeetingActionItem(owner=m_colon.group(1).strip(), task=task[:500], due_date=_extract_due(task), priority=_priority_for(task)))
        elif m_he:
            task = f"{m_he.group(2)} {m_he.group(3)}".strip()
            actions.append(MeetingActionItem(owner=m_he.group(1).strip(), task=task[:500], due_date=_extract_due(task), priority=_priority_for(task)))
        elif m_en:
            task = m_en.group(2).strip()
            actions.append(MeetingActionItem(owner=m_en.group(1).strip(), task=task[:500], due_date=_extract_due(task), priority=_priority_for(task)))

    now_iso = datetime.now(UTC).isoformat()
    inj_note = " ⚠️ זוהה ונחסם ניסיון הזרקת הנחיות." if injection_detected else ""
    summary_he = f"סיכום '{title}': {len(decisions)} החלטות, {len(actions)} משימות, {len(risks)} סיכונים.{inj_note}"
    rec = MeetingSummaryRecord(
        meeting_id=mid, tenant_id=tid, title=title.strip() or "Untitled Meeting",
        decisions=decisions, action_items=actions, risks=risks, summary_he=summary_he,
        injection_detected=injection_detected, untrusted_source="meeting_transcript",
        read_only=True, executed=False, created_at=now_iso,
    )
    with _db(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO meetings (meeting_id, tenant_id, title, decisions_json, actions_json, risks_json, "
            "summary_he, injection_detected, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                rec.meeting_id, tid, rec.title, json.dumps(rec.decisions, ensure_ascii=False),
                json.dumps([a.model_dump(mode="json") for a in rec.action_items], ensure_ascii=False),
                json.dumps(rec.risks, ensure_ascii=False), rec.summary_he, int(rec.injection_detected), rec.created_at,
            ),
        )
        conn.commit()
    return rec


def list_meetings(*, tenant_id: str = "default", limit: int = 25, db_path: str | Path | None = None) -> list[MeetingSummaryRecord]:
    """List analyzed meetings strictly scoped to tenant_id."""
    tid = (tenant_id or "default").strip() or "default"
    with _db(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM meetings WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ?",
            (tid, max(1, min(limit, 100))),
        ).fetchall()
    return [
        MeetingSummaryRecord(
            meeting_id=r["meeting_id"], tenant_id=r["tenant_id"], title=r["title"],
            decisions=json.loads(r["decisions_json"]),
            action_items=[MeetingActionItem(**x) for x in json.loads(r["actions_json"])],
            risks=json.loads(r["risks_json"]), summary_he=r["summary_he"],
            injection_detected=bool(r["injection_detected"]), untrusted_source="meeting_transcript",
            read_only=True, executed=False, created_at=r["created_at"],
        )
        for r in rows
    ]


def propose_followup_bundle(
    *, meeting_id: str, title: str = "", action_count: int = 0,
    recipients: list[str] | None = None, summary_he: str = "", tenant_id: str = "default",
) -> dict[str, Any]:
    """Return a HITL-gated follow-up bundle proposal (never auto-sends or creates calendar writes)."""
    tid = (tenant_id or "default").strip() or "default"
    safe_recipients = [_mask_line(r) for r in (recipients or []) if r.strip()]
    return {
        "ok": True, "meeting_id": meeting_id.strip(), "title": title.strip(), "tenant_id": tid,
        "action_count": max(0, action_count), "recipients": safe_recipients,
        "summary_he": _mask_line(summary_he), "hitl_required": True, "executed": False,
        "allow_auto_approve": False, "approval_action": "meeting_followup_bundle", "risk_level": "MEDIUM",
    }


__all__ = ["analyze_meeting_notes", "list_meetings", "propose_followup_bundle"]

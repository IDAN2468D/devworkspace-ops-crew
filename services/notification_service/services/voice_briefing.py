"""Phase 9.4 Voice-First Hebrew Morning Briefing & Voice HITL Guardrail."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from services.notification_service.channels import build_telegram_payload
from services.notification_service.voice_reply import (
    build_simli_avatar_markup,
    send_telegram_voice_reply,
)
from services.notification_service.voice_summarizer import summarize_for_hebrew_voice
from services.ops_agent_service.guardrails import AgentGuardrails, wrap_untrusted_data
from shared.schemas_phase9 import VoiceBriefingPayload

DEFAULT_WEATHER_CITY = "Rishon LeZion"
DEFAULT_WEATHER_SUMMARY_HE = "ראשון לציון: 24°C, בהיר ונעים"
DIRECT_VOICE_ALLOWED_RISKS = frozenset({"LOW", "MEDIUM"})
EXPLICIT_CONFIRM_RISKS = frozenset({"HIGH", "CRITICAL"})

_APPROVE_RE = re.compile(r"(?:אשר|מאשר|תאשר|אישור|\bapprove\b|\bconfirm\b)", re.IGNORECASE)
_REJECT_RE = re.compile(r"(?:דחה|דוחה|תדחה|דחייה|בטל|תבטל|\breject\b|\bdeny\b|\bcancel\b)", re.IGNORECASE)
_EXPLICIT_PHRASE_RE = re.compile(
    r"(?:אני\s+(?:מאשר|דוחה)\s+סופית|אישור\s+מפורש|דחייה\s+מפורשת|מאשר\s+בביטחון"
    r"|explicit\s+(?:confirm|approve|reject)|confirm\s+(?:critical|high|action)|reject\s+confirm)",
    re.IGNORECASE,
)
_ACTION_ID_RE = re.compile(
    r"(?:(?:action[_\s-]*id|action|פעולה|מזהה)\s*[:=#]?\s*([A-Za-z0-9][A-Za-z0-9_-]{2,40})"
    r"|\b((?:act|hitl|ops|restart)_[A-Za-z0-9_-]{2,36})\b)",
    re.IGNORECASE,
)


class VoiceHitlDecision(BaseModel):
    allowed: bool
    execute_directly: bool
    decision: Literal["approve", "reject", "unknown"]
    risk_level: str
    action_id: str | None = None
    explicit_action_id_spoken: bool = False
    explicit_phrase_matched: bool = False
    requires_button_confirmation: bool = False
    blocked_reason: str | None = None
    wrapped_transcript: str
    reply_text_he: str
    reply_markup: dict[str, Any] | None = None


def build_morning_briefing_payload(
    *,
    weather_summary_he: str = DEFAULT_WEATHER_SUMMARY_HE,
    calendar_count: int = 0,
    open_prs_count: int = 0,
    usd_ils_rate: float = 3.72,
    pending_hitl_count: int = 0,
    date_iso: str | None = None,
    city: str = DEFAULT_WEATHER_CITY,
) -> VoiceBriefingPayload:
    """Assemble a Hebrew morning briefing payload ready for voice_reply / simli_avatar."""
    resolved_date = (date_iso or datetime.now(UTC).date().isoformat()).strip()
    weather_clean = (weather_summary_he or DEFAULT_WEATHER_SUMMARY_HE).strip()
    weather_clause = (
        weather_clean
        if ("ראשון לציון" in weather_clean or city.lower() in weather_clean.lower())
        else f"{city}: {weather_clean}"
    )
    raw_script = (
        f"בוקר טוב! תדריך הבוקר שלך לתאריך {resolved_date}. "
        f"מזג האוויר — {weather_clause}. "
        f"ביומן יש {calendar_count} פגישות מתוכננות היום, "
        f"וב-GitHub ממתינות {open_prs_count} בקשות משיכה פתוחות. "
        f"שער הדולר שקל עומד על {usd_ils_rate:.2f} שקלים. "
        f"בתור ה-HITL ממתינות {pending_hitl_count} פעולות לאישור."
    )
    return VoiceBriefingPayload(
        date_iso=resolved_date,
        weather_summary_he=weather_clean,
        calendar_count=calendar_count,
        open_prs_count=open_prs_count,
        usd_ils_rate=round(float(usd_ils_rate), 4),
        pending_hitl_count=pending_hitl_count,
        script_he=summarize_for_hebrew_voice(raw_script).spoken_text,
    )


async def deliver_voice_briefing(
    chat_id: str,
    payload: VoiceBriefingPayload,
    settings: Any,
    *,
    send_text: Any = None,
    dry_run: bool | None = None,
) -> dict[str, Any]:
    """Deliver a Hebrew morning briefing via Telegram voice note and optional Simli avatar link."""
    voice_res = await send_telegram_voice_reply(chat_id, payload.script_he, settings, dry_run=dry_run)
    _, simli_kb = build_simli_avatar_markup(str(getattr(settings, "simli_mini_app_url", "") or ""))
    card_text = (
        f"🌅 **תדריך בוקר קולי ({payload.date_iso})**\n"
        f"• מזג אוויר: {payload.weather_summary_he}\n"
        f"• יומן: {payload.calendar_count} | PRs פתוחים: {payload.open_prs_count}\n"
        f"• USD/ILS: {payload.usd_ils_rate:.2f} | ממתינות ב-HITL: {payload.pending_hitl_count}"
    )
    if send_text is not None and chat_id:
        await send_text(chat_id, card_text, reply_markup=simli_kb)
    return {
        "ok": True,
        "chat_id": chat_id,
        "payload": payload.model_dump(),
        "voice_result": voice_res,
        "has_simli_avatar": simli_kb is not None,
    }


def _extract_spoken_action_id(text: str) -> str | None:
    match = _ACTION_ID_RE.search(text or "")
    if not match:
        return None
    return (match.group(1) or match.group(2) or "").strip() or None


def parse_voice_hitl_command(
    transcript: str,
    *,
    risk_level: str,
    target_action_id: str | None = None,
    chat_id: str = "dry-run-chat",
) -> VoiceHitlDecision:
    """Parse a Hebrew/English voice transcript for HITL approval with strict risk guardrails."""
    raw = (transcript or "").strip()
    risk = (risk_level or "HIGH").strip().upper()
    guard = AgentGuardrails().check_untrusted_data(raw, source="telegram_voice")
    if not guard.allowed:
        return VoiceHitlDecision(
            allowed=False, execute_directly=False, decision="unknown", risk_level=risk,
            action_id=target_action_id, blocked_reason=f"guardrail_blocked:{guard.reason}",
            wrapped_transcript=wrap_untrusted_data(raw, "telegram_voice"),
            reply_text_he="⛔ התמלול הקולי נחסם על ידי מנגנון האבטחה (חשד להזרקת הנחיות).",
        )

    has_approve, has_reject = bool(_APPROVE_RE.search(raw)), bool(_REJECT_RE.search(raw))
    decision: Literal["approve", "reject", "unknown"] = (
        "approve" if has_approve and not has_reject else ("reject" if has_reject and not has_approve else "unknown")
    )
    spoken_id = _extract_spoken_action_id(raw)
    explicit_phrase = bool(_EXPLICIT_PHRASE_RE.search(raw))
    resolved_id = spoken_id or (target_action_id.strip() if target_action_id else None)

    if decision == "unknown" or not resolved_id:
        return VoiceHitlDecision(
            allowed=False, execute_directly=False, decision=decision, risk_level=risk,
            action_id=resolved_id, explicit_action_id_spoken=bool(spoken_id),
            explicit_phrase_matched=explicit_phrase, blocked_reason="ambiguous_intent_or_missing_action_id",
            wrapped_transcript=guard.sanitized_text,
            reply_text_he="❓ לא זוהתה החלטת אישור/דחייה ברורה או מזהה פעולה. נא להשתמש בכפתורי האישור בטלגרם.",
        )

    if risk in DIRECT_VOICE_ALLOWED_RISKS:
        verb_he = "אושרה" if decision == "approve" else "נדחתה"
        return VoiceHitlDecision(
            allowed=True, execute_directly=True, decision=decision, risk_level=risk,
            action_id=resolved_id, explicit_action_id_spoken=bool(spoken_id),
            explicit_phrase_matched=explicit_phrase, wrapped_transcript=guard.sanitized_text,
            reply_text_he=f"🎙️ פעולה `{resolved_id}` ({risk}) {verb_he} ישירות באמצעות הודעה קולית.",
        )

    id_matches = bool(spoken_id) and (target_action_id is None or spoken_id.lower() == target_action_id.strip().lower())
    if id_matches and explicit_phrase:
        verb_he = "אושרה" if decision == "approve" else "נדחתה"
        return VoiceHitlDecision(
            allowed=True, execute_directly=True, decision=decision, risk_level=risk,
            action_id=resolved_id, explicit_action_id_spoken=True, explicit_phrase_matched=True,
            wrapped_transcript=guard.sanitized_text,
            reply_text_he=f"🔐 פעולה `{resolved_id}` ({risk}) {verb_he} לאחר זיהוי מפורש של מזהה הפעולה וביטוי אישור.",
        )

    kb = build_telegram_payload(chat_id=chat_id, text="", action_id=resolved_id, include_edit=False).get("reply_markup")
    return VoiceHitlDecision(
        allowed=False, execute_directly=False, decision=decision, risk_level=risk,
        action_id=resolved_id, explicit_action_id_spoken=bool(spoken_id),
        explicit_phrase_matched=explicit_phrase, requires_button_confirmation=True,
        blocked_reason="high_risk_requires_explicit_action_id_and_phrase",
        wrapped_transcript=guard.sanitized_text, reply_markup=kb,
        reply_text_he=(
            f"🛡️ פעולה `{resolved_id}` מסווגת כ-**{risk}** ואינה מאושרת בקול בלבד.\n"
            "יש ללחוץ על כפתור האישור למטה או לומר במפורש את מזהה הפעולה + 'אני מאשר סופית'."
        ),
    )

"""Phase 10.3 Smart Hebrew Spoken-Voice Summarizer (~25-35s) + Telegram Inline Buttons."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

VOICE_SUMMARY_TARGET_SECONDS: int = int(os.getenv("VOICE_SUMMARY_TARGET_SECONDS", "30"))
WORDS_PER_SECOND_HE: float = 3.3

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://[^\s)]+)\)")
_URL_RE = re.compile(r"https?://\S+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*$", re.MULTILINE)
_MD_NOISE_RE = re.compile(r"[*_~#>|]+")
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*•▪▫🔹🔸✅❌⚠️]|\d+[.)])\s*", re.MULTILINE)
_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟])\s+")

_PRIORITY_MARKERS = (
    "סיכום", "מסקנה", "התראה", "תקלה", "שגיאה", "דחוף", "נדרש אישור", "הושלם", "המלצה",
    "summary", "alert", "error", "critical", "failed", "approved", "completed", "action",
)

_BUTTON_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("hitl", "אישור", "ממתין לאישור", "approve"), "✅ אשר פעולות LOW", "hitl:approve_low"),
    (("ci", "pytest", "ruff", "build", "טסט", "בדיקות", "pr"), "🧪 הרץ בדיקות ממוקדות", "ops:run_tests"),
    (("alert", "prometheus", "incident", "תקלה", "התראה"), "🔍 אבחון SRE מעמיק", "sre:investigate"),
    (("playbook", "dag", "אוטומציה", "תזמון"), "▶️ נהל Playbooks", "playbook:list"),
    (("scorecard", "cve", "catalog", "קטלוג", "ציון"), "📊 צפה ב-Scorecards", "catalog:summary"),
)


@dataclass(frozen=True)
class VoiceSummaryResult:
    spoken_text: str
    word_count: int
    estimated_seconds: float
    was_summarized: bool
    inline_keyboard: dict[str, list[list[dict[str, str]]]]


def clean_text_for_speech(text: str) -> str:
    """Strip code blocks, URLs, Markdown tables/symbols, and HTML into clean spoken prose."""
    raw = text or ""
    cleaned = _FENCED_CODE_RE.sub(" ", raw)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub("", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = _TABLE_SEP_RE.sub(" ", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _BULLET_PREFIX_RE.sub("", cleaned)
    cleaned = _MD_NOISE_RE.sub(" ", cleaned)
    lines = [ln.strip(" .,-:;") for ln in cleaned.splitlines() if ln.strip(" .,-:;")]
    joined = ". ".join(lines)
    joined = _WHITESPACE_RE.sub(" ", joined).replace("..", ".").strip(" .")
    return f"{joined}." if joined else ""


def _sentence_priority(sentence: str, idx: int) -> int:
    low = sentence.lower()
    score = 2 if idx == 0 else 0
    if any(marker in low for marker in _PRIORITY_MARKERS):
        score += 3
    if any(ch.isdigit() for ch in sentence):
        score += 1
    return score


def extract_followup_buttons(
    text: str,
    *,
    was_summarized: bool = False,
    max_buttons: int = 4,
) -> dict[str, list[list[dict[str, str]]]]:
    """Extract relevant Telegram InlineKeyboard follow-up action buttons from text."""
    low = (text or "").lower()
    buttons: list[dict[str, str]] = []
    seen_callbacks: set[str] = set()

    for keywords, label, callback_data in _BUTTON_RULES:
        if any(k in low for k in keywords) and callback_data not in seen_callbacks:
            buttons.append({"text": label, "callback_data": callback_data})
            seen_callbacks.add(callback_data)
        if len(buttons) >= max_buttons - (1 if was_summarized else 0):
            break

    if was_summarized or not buttons:
        buttons.append({"text": "📄 הצג פירוט מלא", "callback_data": "voice:full_text"})

    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    return {"inline_keyboard": rows}


def summarize_for_hebrew_voice(
    text: str,
    *,
    target_seconds: int | None = None,
) -> VoiceSummaryResult:
    """Summarize text into natural spoken Hebrew (~90-120 words for 30s) + inline buttons."""
    seconds = max(10, min(90, int(target_seconds or VOICE_SUMMARY_TARGET_SECONDS)))
    max_words = max(35, min(240, int(round(seconds * WORDS_PER_SECOND_HE * 1.15))))
    target_words = max(30, int(round(seconds * WORDS_PER_SECOND_HE)))

    cleaned = clean_text_for_speech(text)
    if not cleaned:
        return VoiceSummaryResult("", 0, 0.0, False, extract_followup_buttons(text, was_summarized=False))

    words = cleaned.split()
    if len(words) <= max_words:
        return VoiceSummaryResult(
            cleaned, len(words), round(len(words) / WORDS_PER_SECOND_HE, 1), False,
            extract_followup_buttons(text, was_summarized=False),
        )

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned) if s.strip()]
    ranked = sorted(range(len(sentences)), key=lambda i: (-_sentence_priority(sentences[i], i), i))

    chosen_idx: list[int] = []
    used_words = 0
    for idx in ranked:
        s_words = len(sentences[idx].split())
        if used_words + s_words <= max_words:
            chosen_idx.append(idx)
            used_words += s_words
        if used_words >= target_words:
            break

    if not chosen_idx:
        spoken = " ".join(words[:target_words]).rstrip(" ,.;:") + "."
    else:
        chosen_idx.sort()
        spoken = " ".join(sentences[i] for i in chosen_idx).strip()
        if not spoken.endswith((".", "!", "?", "؟")):
            spoken += "."

    final_words = len(spoken.split())
    return VoiceSummaryResult(
        spoken_text=spoken,
        word_count=final_words,
        estimated_seconds=round(final_words / WORDS_PER_SECOND_HE, 1),
        was_summarized=True,
        inline_keyboard=extract_followup_buttons(text, was_summarized=True),
    )

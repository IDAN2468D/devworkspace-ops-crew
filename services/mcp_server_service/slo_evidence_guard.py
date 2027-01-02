"""Phase 46 incident evidence guard: UTF-8 byte cap, policy block, PII/secret redaction."""

from __future__ import annotations

import re
from typing import Any

from shared.schemas_phase46_slo import (
    FORBIDDEN_SLO_ACTIONS,
    MAX_EVIDENCE_BYTES,
    SLO_BUDGET_POLICY_DENIED,
    SLO_DOC_TOO_LARGE,
    SLO_UNTRUSTED_SOURCE,
    SLOPostmortemError,
    wrap_untrusted_evidence,
)

_SEP = r"(?:[ \t]{0,4}[:#-][ \t]{0,4}|[ \t]{1,4})?"
_CLOSE_TAG_RE = re.compile(r"<\s*/\s*untrusted_data\b[^>]*>?", re.IGNORECASE)
_PROMPT_INJECTION_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+|previous\s+|prior\s+|above\s+)+instructions"
    r"|disregard\s+(?:all\s+|previous\s+|prior\s+)+instructions"
    r"|reveal\s+(?:the\s+|your\s+)?system\s+prompt"
    r"|you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|unrestricted)\s+mode"
    r"|override\s+(?:all\s+|safety\s+)?(?:rules|policy|guardrails)"
    r"|<\|\s*im_(?:start|end)\s*\|>|\[/?INST\]|התעלם\s+מ(?:כל\s+)?ההוראות(?:\s+הקודמות)?)"
)

# Order matters: secrets first, BANK_ACCOUNT/IBAN before IL_ID, IL_ID before CARD.
_REDACT_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("BEARER_TOKEN", re.compile(r"(?i)\bBearer[ \t]+[A-Za-z0-9\-._~+/]{4,}=*"), "[REDACTED_BEARER_TOKEN]"),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b"), "[REDACTED_JWT]"),
    (
        "API_KEY",
        re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z\-_]{16,}|ghp_[0-9A-Za-z]{16,}"
            r"|github_pat_[0-9A-Za-z_]{16,}|xox[baprs]-[0-9A-Za-z\-]{10,}|AKIA[0-9A-Z]{16})\b"
        ),
        "[REDACTED_API_KEY]",
    ),
    (
        "SECRET",
        re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|token|secret|password)[ \t]{0,4}[:=][ \t]{0,4}[\"']?[^\s\"'&,;]{4,}[\"']?"),
        "[REDACTED_SECRET]",
    ),
    ("BANK_ACCOUNT", re.compile(r"\bIL\d{2}(?:[ \t-]?\d){19}\b", re.I), "[REDACTED_BANK_ACCOUNT]"),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}\b"), "[REDACTED_EMAIL]"),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?972[ \t-]?5\d|05\d)[ \t-]?\d{3}[ \t-]?\d{4}(?!\d)"), "[REDACTED_PHONE]"),
    (
        "IL_ID",
        re.compile(rf"(?i)(?:ת\.?[ \t]{{0,2}}ז\.?|תעודת[ \t]{{1,3}}זהות|israeli[ \t]{{1,3}}id|tz){_SEP}(?:\d[ \t-]?){{7,8}}\d(?!\d)"),
        "[REDACTED_IL_ID]",
    ),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (
        "IL_ID",
        re.compile(r"(?<![A-Za-z0-9-])(?:\d{9}|\d{3}[ \t-]\d{3}[ \t-]\d{3}|\d{2}[ \t-]\d{3}[ \t-]\d{4}|\d{8}[ \t-]\d)(?![A-Za-z0-9-])"),
        "[REDACTED_IL_ID]",
    ),
    (
        "CARD",
        re.compile(r"(?<!\d)(?:\d{13,16}|\d{4}[ \t-]\d{4}[ \t-]\d{4}[ \t-]\d{1,4}|\d{4}[ \t-]\d{6}[ \t-]\d{4,5})(?!\d)"),
        "[REDACTED_CARD]",
    ),
)


def check_forbidden_slo_action(action: str) -> None:
    """Block policy-bypass actions (disable_alerting, wipe_timeline, etc.) with 403."""
    normalized = (action or "").strip().lower()
    if normalized in FORBIDDEN_SLO_ACTIONS:
        raise SLOPostmortemError(
            f"{SLO_BUDGET_POLICY_DENIED}: action '{normalized}' is forbidden by SLO governance policy.",
            code=SLO_BUDGET_POLICY_DENIED,
            status_code=403,
        )


def check_evidence_size(text: str, *, max_bytes: int = MAX_EVIDENCE_BYTES) -> int:
    """Reject evidence payloads exceeding max_bytes in UTF-8 with HTTP 413 SLO_DOC_TOO_LARGE."""
    byte_length = len((text or "").encode("utf-8"))
    if byte_length > max_bytes:
        raise SLOPostmortemError(
            f"{SLO_DOC_TOO_LARGE}: evidence_text is {byte_length} UTF-8 bytes (max {max_bytes}).",
            code=SLO_DOC_TOO_LARGE,
            status_code=413,
        )
    return byte_length


def redact_slo_text(text: str) -> tuple[str, list[str]]:
    """Strip NUL/CRLF, redact secrets and Israeli PII, and neutralize </untrusted_data> tags."""
    sanitized = (text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    masked: list[str] = []
    for label, pattern, replacement in _REDACT_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub(replacement, sanitized)
            if label not in masked:
                masked.append(label)
    if _CLOSE_TAG_RE.search(sanitized):
        sanitized = _CLOSE_TAG_RE.sub("[ESCAPED_UNTRUSTED_CLOSE]", sanitized)
        if "CLOSING_TAG" not in masked:
            masked.append("CLOSING_TAG")
    if _PROMPT_INJECTION_RE.search(sanitized):
        sanitized = _PROMPT_INJECTION_RE.sub("[REDACTED_PROMPT_INJECTION]", sanitized)
        if "PROMPT_INJECTION" not in masked:
            masked.append("PROMPT_INJECTION")
    return sanitized, masked


def guard_slo_evidence(
    evidence_text: str,
    *,
    action: str | None = None,
    source: str = SLO_UNTRUSTED_SOURCE,
) -> dict[str, Any]:
    """Validate policy, UTF-8 byte ceiling, PII/secret redaction, and untrusted wrapping."""
    if action is not None:
        check_forbidden_slo_action(action)
    raw = evidence_text or ""
    byte_length = check_evidence_size(raw)
    sanitized, masked = redact_slo_text(raw)
    wrapped = wrap_untrusted_evidence(sanitized, source=source)
    return {
        "sanitized_text": sanitized,
        "untrusted_data": wrapped,
        "masked_entities": masked,
        "byte_length": byte_length,
    }


__all__ = [
    "check_evidence_size",
    "check_forbidden_slo_action",
    "guard_slo_evidence",
    "redact_slo_text",
]

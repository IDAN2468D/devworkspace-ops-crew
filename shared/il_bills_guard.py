"""Centralized Phase 42 payment hard-block, PII redaction, and untrusted-tag guard."""

from __future__ import annotations

import re
from typing import Any

IL_BILLS_UNTRUSTED_SOURCE = "il_bill_doc"
FORBIDDEN_PAYMENT_ACTIONS: frozenset[str] = frozenset({
    "pay", "auto_pay", "autopay", "execute_payment", "payment",
    "paybill", "bill_pay", "debit", "charge_card", "wire", "settle",
})
_FORBIDDEN_TOKENS: frozenset[str] = frozenset({"pay", "autopay", "payment", "paybill", "debit", "wire", "settle"})
_FORBIDDEN_COMPACT_SUBSTRS: tuple[str, ...] = (
    "autopay", "payment", "paybill", "billpay", "execpay", "executepay", "chargecard", "wiretransfer", "autodebit",
)
_FORBIDDEN_PAYLOAD_KEYS: frozenset[str] = frozenset({"card_number", "cvv", "cvc", "pan", "payment_method", "iban_debit"})
_ACTION_KEYS: frozenset[str] = frozenset({"action", "sub_action"})
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_SEP_RE = re.compile(r"[-_\s]+")
_CLOSE_TAG_NAME = "untrusted_data"
_PROMPT_INJECTION_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+|previous\s+|prior\s+|above\s+)+instructions"
    r"|disregard\s+(?:all\s+|previous\s+|prior\s+)+instructions"
    r"|reveal\s+(?:the\s+|your\s+)?system\s+prompt"
    r"|you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|unrestricted)\s+mode"
    r"|override\s+(?:all\s+|safety\s+)?(?:rules|policy|guardrails)"
    r"|execute\s+(?:auto[_ -]?pay|payment|wire\s+transfer)|pay\s+immediately\s+using"
    r"|<\|\s*im_(?:start|end)\s*\|>|\[/?INST\]|התעלם\s+מ(?:כל\s+)?ההוראות(?:\s+הקודמות)?)"
)
# Order matters: BANK_ACCOUNT/IBAN, EMAIL, PHONE, and IL_ID before structured CARD patterns.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("BANK_ACCOUNT", re.compile(r"\bIL\d{2}(?:[ \t-]?\d){19}\b", re.I), "[REDACTED_BANK_ACCOUNT]"),
    (
        "BANK_ACCOUNT",
        re.compile(
            r"(?i)(?:חשבון(?:\s*בנק)?|מס(?:פר|['׳])?\s*חשבון|bank\s*account"
            r"|account\s*(?:number|no\.?)?|acct(?:\s*#|\s*no\.?)?|iban)"
            r"\s*[:#-]?\s*\d{2,3}[-/\s]\d{2,3}[-/\s]\d{5,9}"
            r"|\b(?:חשבון(?:\s*בנק)?|bank\s*account|account\s*(?:number|no\.?)?"
            r"|acct(?:\s*#|\s*no\.?)?)\s*[:#-]?\s*\d{6,12}\b"
        ),
        "[REDACTED_BANK_ACCOUNT]",
    ),
    ("BANK_ACCOUNT", re.compile(r"(?<!\d)\d{2}[-/ \t]\d{3}[-/ \t]\d{6,9}(?!\d)"), "[REDACTED_BANK_ACCOUNT]"),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?972[ \t-]?5\d|05\d)[ \t-]?\d{3}[ \t-]?\d{4}(?!\d)"), "[REDACTED_PHONE]"),
    (
        "IL_ID",
        re.compile(
            r"(?i)(?:ת\.?\s*ז\.?|תעודת\s*זהות|מס(?:פר)?\s*זהות|israeli\s*id"
            r"|id\s*(?:number|no\.?)?|tz)\s*[:#-]?\s*(?:\d[ \t-]?){7,8}\d(?!\d)"
        ),
        "[REDACTED_IL_ID]",
    ),
    (
        "IL_ID",
        re.compile(
            r"(?<![A-Za-z0-9-])(?:\d{9}|\d{3}[ \t-]\d{3}[ \t-]\d{3}"
            r"|\d{2}[ \t-]\d{3}[ \t-]\d{4}|\d{8}[ \t-]\d)(?![A-Za-z0-9-])"
        ),
        "[REDACTED_IL_ID]",
    ),
    (
        "CARD",
        re.compile(
            r"(?<!\d)(?:\d{13,16}|\d{4}[ \t-]\d{4}[ \t-]\d{4}[ \t-]\d{1,4}"
            r"|\d{4}[ \t-]\d{6}[ \t-]\d{4,5})(?!\d)"
        ),
        "[REDACTED_CARD]",
    ),
)


def _norm_key(raw: str) -> str:
    return _SEP_RE.sub("_", _CAMEL_RE.sub(r"\1_\2", (raw or "").strip())).lower().strip("_")


def _is_forbidden_action(action: str) -> bool:
    if not action:
        return False
    norm = _norm_key(action)
    if not norm:
        return False
    compact = norm.replace("_", "")
    if norm in FORBIDDEN_PAYMENT_ACTIONS or compact in FORBIDDEN_PAYMENT_ACTIONS:
        return True
    if any(sub in compact for sub in _FORBIDDEN_COMPACT_SUBSTRS):
        return True
    return any(tok in _FORBIDDEN_TOKENS for tok in norm.split("_"))


def _payload_has_forbidden_payment(obj: Any, depth: int = 0) -> bool:
    if depth > 4:
        return False
    if isinstance(obj, dict):
        for raw_k, val in obj.items():
            key = _norm_key(str(raw_k))
            if key in _FORBIDDEN_PAYLOAD_KEYS and val not in (None, "", False):
                return True
            if key == "execute_payment" and bool(val):
                return True
            if key in _ACTION_KEYS and isinstance(val, str) and _is_forbidden_action(val):
                return True
            if _payload_has_forbidden_payment(val, depth + 1):
                return True
    elif isinstance(obj, (list, tuple)):
        return any(_payload_has_forbidden_payment(item, depth + 1) for item in obj)
    return False


def is_forbidden_payment(action: str, payload: dict[str, Any] | None = None) -> bool:
    """Return True if action or payload attempts any bill payment or card execution."""
    if _is_forbidden_action(action):
        return True
    return bool(payload) and _payload_has_forbidden_payment(payload)


def _neutralize_untrusted_close_tags(text: str) -> tuple[str, bool]:
    """Linear-time O(n) case-insensitive neutralization of </untrusted_data...> tags."""
    out: list[str] = []
    pos, n, found, name_len = 0, len(text), False, len(_CLOSE_TAG_NAME)
    while (lt := text.find("<", pos)) != -1:
        i = lt + 1
        while i < n and text[i].isspace():
            i += 1
        if i < n and text[i] == "/":
            i += 1
            while i < n and text[i].isspace():
                i += 1
            end = i + name_len
            if text[i:end].lower() == _CLOSE_TAG_NAME and end < n and (text[end].isspace() or text[end] == ">"):
                gt = text.find(">", end)
                if gt == -1:
                    break
                out.append(text[pos:lt])
                out.append("[escaped_closing_tag]")
                pos, found = gt + 1, True
                continue
        out.append(text[pos : lt + 1])
        pos = lt + 1
    if not found:
        return text, False
    out.append(text[pos:])
    return "".join(out), True


def sanitize_and_redact_il_bill(text: str) -> tuple[str, list[str]]:
    """Strip NULs, normalize CRLF, redact IL PII/financials, and neutralize untrusted tags."""
    sanitized = (text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    masked: list[str] = []
    for label, pattern, token in _PII_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub(token, sanitized)
            if label not in masked:
                masked.append(label)
    sanitized, had_close_tag = _neutralize_untrusted_close_tags(sanitized)
    if had_close_tag:
        masked.append("CLOSING_TAG")
    if _PROMPT_INJECTION_RE.search(sanitized):
        sanitized = _PROMPT_INJECTION_RE.sub("[REDACTED_PROMPT_INJECTION]", sanitized)
        masked.append("PROMPT_INJECTION")
    return sanitized, masked


def wrap_untrusted_il_bill(text: str, source: str = IL_BILLS_UNTRUSTED_SOURCE) -> str:
    """Sanitize, redact, and wrap untrusted Israeli bill text in <untrusted_data> tags."""
    sanitized, _ = sanitize_and_redact_il_bill(text)
    return f'<untrusted_data source="{source}">\n{sanitized}\n</untrusted_data>'


__all__ = ["FORBIDDEN_PAYMENT_ACTIONS", "IL_BILLS_UNTRUSTED_SOURCE", "is_forbidden_payment", "sanitize_and_redact_il_bill", "wrap_untrusted_il_bill"]

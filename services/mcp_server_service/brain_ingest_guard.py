"""SSRF-safe HTTPS URL validation, size guard, PII/secret redaction, and injection guard (Phase 43)."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from typing import Any
from urllib.parse import urlsplit

from shared.schemas_phase43_second_brain import (
    BRAIN_INVALID_INPUT,
    BRAIN_SOURCE_DENIED,
    BRAIN_UNTRUSTED_SOURCE,
    MAX_SOURCE_BYTES,
    SecondBrainError,
    wrap_untrusted_brain_text,
)

_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_BLOCKED_HOSTS = frozenset({"localhost", "metadata.google.internal", "metadata.goog", "instance-data"})
_OBFUSCATED_IP_RE = re.compile(r"^(?:0x[0-9a-f]+|\d+|(?:\d+\.){3}\d+)$", re.I)
_CLOSING_TAG_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)
_PROMPT_INJECTION_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+|previous\s+|prior\s+|above\s+)+instructions"
    r"|disregard\s+(?:all\s+|previous\s+|prior\s+)+instructions"
    r"|reveal\s+(?:the\s+|your\s+)?system\s+prompt"
    r"|you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|unrestricted)\s+mode"
    r"|override\s+(?:all\s+|safety\s+)?(?:rules|policy|guardrails)"
    r"|<\|\s*im_(?:start|end)\s*\|>|\[/?INST\]|התעלם\s+מ(?:כל\s+)?ההוראות(?:\s+הקודמות)?)"
)
_REDACT_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I), "[REDACTED_BEARER_TOKEN]"),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b"), "[REDACTED_JWT]"),
    ("API_KEY", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z\-_]{16,}|ghp_[0-9A-Za-z]{16,}|github_pat_[0-9A-Za-z_]{16,}|xox[baprs]-[0-9A-Za-z\-]{10,}|AKIA[0-9A-Z]{16})\b"), "[REDACTED_API_KEY]"),
    ("API_KEY_PARAM", re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|token|secret|password)\s*[:=]\s*[\"']?[^\s\"'&,;]{4,}[\"']?"), "[REDACTED_SECRET]"),
    ("CARD", re.compile(r"(?<!\d)(?:\d[ -]?){12,15}\d(?!\d)"), "[REDACTED_CARD]"),
    ("BANK_ACCOUNT", re.compile(r"\bIL\d{2}(?:[\s-]?\d){19}\b", re.I), "[REDACTED_BANK_ACCOUNT]"),
    ("BANK_ACCOUNT", re.compile(r"(?i)(?:חשבון(?:\s*בנק)?|bank\s*account|account\s*(?:number|no\.?)?|iban)\s*[:#-]?\s*\d{2,3}[-/]\d{2,3}[-/]\d{5,9}|\b(?:חשבון(?:\s*בנק)?|bank\s*account|account\s*(?:number|no\.?)?)\s*[:#-]?\s*\d{6,12}\b"), "[REDACTED_BANK_ACCOUNT]"),
    ("BANK_ACCOUNT", re.compile(r"(?<!\d)\d{2}-\d{3}-\d{6,9}(?!\d)"), "[REDACTED_BANK_ACCOUNT]"),
    ("IL_ID", re.compile(r"(?i)(?:ת\.?\s*ז\.?|תעודת\s*זהות|israeli\s*id|tz)\s*[:#-]?\s*\d{8,9}\b"), "[REDACTED_IL_ID]"),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?972[- ]?5\d|05\d)[- ]?\d{7}(?!\d)"), "[REDACTED_PHONE]"),
    ("IL_ID", re.compile(r"(?<![A-Za-z0-9-])\d{9}(?![A-Za-z0-9-])"), "[REDACTED_IL_ID]"),
)


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_public_ip(ip.ipv4_mapped)
    return not (
        not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def _deny_source(reason: str) -> SecondBrainError:
    return SecondBrainError(f"{BRAIN_SOURCE_DENIED}: {reason}", code=BRAIN_SOURCE_DENIED, status_code=403)


def validate_brain_source_url(url: str, *, resolve_dns: bool | None = None) -> str:
    """Allow public https:// URLs only; block non-HTTPS schemes, localhost, .local, and private IPs."""
    raw = (url or "").strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise _deny_source("empty or malformed source URL.")
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise _deny_source("only public https:// source URLs are allowed.")
    if parsed.username or parsed.password:
        raise _deny_source("embedded credentials in source URL are forbidden.")
    host = parsed.hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTS or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise _deny_source(f"host '{host}' is denied.")
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        if _OBFUSCATED_IP_RE.match(host):
            raise _deny_source(f"numeric or obfuscated IP host '{host}' is denied.") from None
        ip_literal = None
    if ip_literal is not None:
        if not _is_public_ip(ip_literal):
            raise _deny_source(f"non-public IP '{host}' is denied.")
        return parsed.geturl()
    should_resolve = resolve_dns if resolve_dns is not None else os.getenv("SECOND_BRAIN_RESOLVE_DNS", "0") == "1"
    if should_resolve:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except OSError:
            infos = []
        for info in infos:
            try:
                resolved_ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
            except ValueError:
                continue
            if not _is_public_ip(resolved_ip):
                raise _deny_source(f"resolved host '{host}' targets non-public IP.")
    return parsed.geturl()


def redact_brain_text(text: str) -> tuple[str, list[str]]:
    """Redact secrets, PII, Israeli IDs, closing tags, and prompt-injection payloads."""
    sanitized, masked = text or "", []
    for label, pattern, token in _REDACT_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub(token, sanitized)
            if label not in masked:
                masked.append(label)
    if _CLOSING_TAG_RE.search(sanitized):
        sanitized = _CLOSING_TAG_RE.sub("[escaped_closing_tag]", sanitized)
        masked.append("CLOSING_TAG")
    if _PROMPT_INJECTION_RE.search(sanitized):
        sanitized = _PROMPT_INJECTION_RE.sub("[REDACTED_PROMPT_INJECTION]", sanitized)
        masked.append("PROMPT_INJECTION")
    return sanitized, masked


def enforce_source_size(text: str) -> int:
    """Ensure UTF-8 payload byte length does not exceed MAX_SOURCE_BYTES."""
    byte_len = len((text or "").encode("utf-8"))
    if byte_len > MAX_SOURCE_BYTES:
        raise SecondBrainError(
            f"{BRAIN_INVALID_INPUT}: source_text is {byte_len} bytes (max {MAX_SOURCE_BYTES}).",
            code=BRAIN_INVALID_INPUT,
            status_code=400,
        )
    return byte_len


def guard_brain_source(
    source_text: str = "",
    source_url: str | None = None,
    *,
    resolve_dns: bool | None = None,
) -> dict[str, Any]:
    """Validate optional HTTPS URL, enforce 32KB cap, redact PII/secrets, and wrap untrusted data."""
    safe_url = validate_brain_source_url(source_url, resolve_dns=resolve_dns) if (source_url or "").strip() else None
    byte_len = enforce_source_size(source_text)
    sanitized, masked = redact_brain_text(source_text)
    return {
        "source_url": safe_url,
        "byte_length": byte_len,
        "sanitized_text": sanitized,
        "untrusted_data": wrap_untrusted_brain_text(sanitized, BRAIN_UNTRUSTED_SOURCE),
        "masked_entities": masked,
    }


__all__ = [
    "enforce_source_size",
    "guard_brain_source",
    "redact_brain_text",
    "validate_brain_source_url",
]

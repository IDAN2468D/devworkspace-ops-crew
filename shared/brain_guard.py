"""Centralized Phase 43 SSRF guard, linear O(n) PII/secret redactor, and strict depth parser."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from typing import Any
from urllib.parse import urlsplit

from shared.il_bills_guard import _neutralize_untrusted_close_tags

BRAIN_UNTRUSTED_SOURCE = "brain_source"
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_BLOCKED_HOSTS = frozenset({"localhost", "metadata.google.internal", "metadata.goog", "instance-data"})
_NUMERIC_LABEL_RE = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]*|[1-9]\d*)$", re.I)
_SEP = r"(?:[ \t]{0,4}[:#-][ \t]{0,4}|[ \t]{1,4})?"
_PROMPT_INJECTION_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+|previous\s+|prior\s+|above\s+)+instructions"
    r"|disregard\s+(?:all\s+|previous\s+|prior\s+)+instructions"
    r"|reveal\s+(?:the\s+|your\s+)?system\s+prompt"
    r"|you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|unrestricted)\s+mode"
    r"|override\s+(?:all\s+|safety\s+)?(?:rules|policy|guardrails)"
    r"|<\|\s*im_(?:start|end)\s*\|>|\[/?INST\]|התעלם\s+מ(?:כל\s+)?ההוראות(?:\s+הקודמות)?)"
)
# Order matters: secrets first, BANK_ACCOUNT/IBAN before IL_ID, IL_ID before structured CARD.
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
        "API_KEY_PARAM",
        re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|token|secret|password)[ \t]{0,4}[:=][ \t]{0,4}[\"']?[^\s\"'&,;]{4,}[\"']?"),
        "[REDACTED_SECRET]",
    ),
    ("BANK_ACCOUNT", re.compile(r"\bIL\d{2}(?:[ \t-]?\d){19}\b", re.I), "[REDACTED_BANK_ACCOUNT]"),
    (
        "BANK_ACCOUNT",
        re.compile(
            rf"(?i)(?:חשבון(?:[ \t]{{1,3}}בנק)?|bank[ \t]{{1,3}}account|account[ \t]{{1,3}}(?:number|no\.?)|iban){_SEP}\d{{2,3}}[-/ \t]\d{{2,3}}[-/ \t]\d{{5,9}}"
            rf"|\b(?:חשבון(?:[ \t]{{1,3}}בנק)?|bank[ \t]{{1,3}}account|account[ \t]{{1,3}}(?:number|no\.?)){_SEP}\d{{6,12}}\b"
        ),
        "[REDACTED_BANK_ACCOUNT]",
    ),
    ("BANK_ACCOUNT", re.compile(r"(?<!\d)\d{2}[-/ \t]\d{3}[-/ \t]\d{5,9}(?!\d)"), "[REDACTED_BANK_ACCOUNT]"),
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


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_public_ip(ip.ipv4_mapped)
    return not (
        not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def _is_numeric_or_radix_host(host: str) -> bool:
    labels = [lbl for lbl in host.split(".") if lbl]
    return bool(labels) and all(_NUMERIC_LABEL_RE.match(lbl) for lbl in labels)


def _deny(reason: str) -> ValueError:
    return ValueError(f"BRAIN_SOURCE_DENIED: {reason}")


def validate_brain_source_url(url: str, *, resolve_dns: bool | None = None) -> str:
    """Allow public https:// URLs on port 443 only; block SSRF, radix IPs, and DNS failures."""
    raw = (url or "").strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise _deny("empty or malformed source URL.")
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise _deny("only public https:// source URLs are allowed.")
    if parsed.username or parsed.password:
        raise _deny("embedded credentials in source URL are forbidden.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise _deny("invalid port in source URL.") from exc
    if port not in (None, 443):
        raise _deny(f"non-standard port '{port}' is forbidden.")
    host = parsed.hostname.lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTS or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise _deny(f"host '{host}' is denied.")
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        if _is_numeric_or_radix_host(host):
            raise _deny(f"numeric or obfuscated IP host '{host}' is denied.") from None
        ip_literal = None
    if ip_literal is not None:
        if not _is_public_ip(ip_literal):
            raise _deny(f"non-public IP '{host}' is denied.")
        return parsed.geturl()
    should_resolve = resolve_dns if resolve_dns is not None else os.getenv("SECOND_BRAIN_RESOLVE_DNS", "0") == "1"
    if should_resolve:
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise _deny(f"DNS resolution failed for host '{host}'.") from exc
        if not infos:
            raise _deny(f"DNS returned no records for host '{host}'.")
        for info in infos:
            try:
                resolved_ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
            except ValueError as exc:
                raise _deny(f"invalid resolved IP for host '{host}'.") from exc
            if not _is_public_ip(resolved_ip):
                raise _deny(f"resolved host '{host}' targets non-public IP.")
    return parsed.geturl()


def sanitize_and_redact_brain_text(text: str) -> tuple[str, list[str]]:
    """Strip NULs, normalize CRLF, redact secrets/PII in O(n), and neutralize closing tags."""
    sanitized = (text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    masked: list[str] = []
    for label, pattern, token in _REDACT_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub(token, sanitized)
            if label not in masked:
                masked.append(label)
    sanitized, had_close = _neutralize_untrusted_close_tags(sanitized)
    if had_close:
        masked.append("CLOSING_TAG")
    if _PROMPT_INJECTION_RE.search(sanitized):
        sanitized = _PROMPT_INJECTION_RE.sub("[REDACTED_PROMPT_INJECTION]", sanitized)
        masked.append("PROMPT_INJECTION")
    return sanitized, masked


def wrap_untrusted_brain_text(text: str, source: str = BRAIN_UNTRUSTED_SOURCE) -> str:
    """Sanitize, redact, and wrap untrusted brain source text in <untrusted_data> tags."""
    sanitized, _ = sanitize_and_redact_brain_text(text)
    return f'<untrusted_data source="{source}">\n{sanitized}\n</untrusted_data>'


def parse_strict_depth(raw: Any, max_depth: int = 3) -> int:
    """Strictly parse traversal depth, rejecting bool, float, non-numeric, <= 0, and > max_depth."""
    if isinstance(raw, bool) or isinstance(raw, float):
        raise ValueError(f"BRAIN_INVALID_INPUT: invalid depth type '{type(raw).__name__}'.")
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str) and raw.strip() and re.fullmatch(r"[+-]?\d+", raw.strip()):
        val = int(raw.strip())
    else:
        raise ValueError(f"BRAIN_INVALID_INPUT: invalid depth value '{raw}'.")
    if val <= 0:
        raise ValueError(f"BRAIN_INVALID_INPUT: depth must be > 0 (got {val}).")
    if val > max_depth:
        raise ValueError(f"BRAIN_DEPTH_EXCEEDED: depth {val} exceeds MAX_DEPTH={max_depth}.")
    return val


__all__ = [
    "BRAIN_UNTRUSTED_SOURCE", "parse_strict_depth", "sanitize_and_redact_brain_text",
    "validate_brain_source_url", "wrap_untrusted_brain_text",
]

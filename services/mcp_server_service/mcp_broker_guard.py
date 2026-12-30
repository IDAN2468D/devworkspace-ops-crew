"""Zero-Trust security guards for Phase 41 — MCP Meta-Broker."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import socket
from collections.abc import Collection
from typing import Any
from urllib.parse import urlsplit

from shared.schemas_phase41_mcp_broker import (
    MCP_SCHEMA_DRIFT,
    MCP_TOOL_SHADOWING,
    MCP_UPSTREAM_DENIED,
    McpBrokerError,
    wrap_untrusted_upstream,
)

_ALLOWED_TRANSPORT = "streamable_http"
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_BLOCKED_HOSTS = frozenset({"localhost", "metadata.google.internal", "metadata.goog", "instance-data"})
_OBFUSCATED_IP_RE = re.compile(r"^(?:0x[0-9a-f]+|\d+|(?:\d+\.){3}\d+)$", re.I)
_CLOSING_TAG_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)
_PROMPT_INJECTION_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+|previous\s+|prior\s+|above\s+)+instructions"
    r"|disregard\s+(?:all\s+|previous\s+|prior\s+)+instructions"
    r"|reveal\s+(?:the\s+|your\s+)?system\s+prompt"
    r"|you\s+are\s+now\s+(?:in\s+)?developer\s+mode"
    r"|override\s+(?:all\s+|safety\s+)?(?:rules|policy|guardrails))"
)
_REDACT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b")),
    ("API_KEY", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z\-_]{16,}|ghp_[0-9A-Za-z]{16,}|github_pat_[0-9A-Za-z_]{16,}|xox[baprs]-[0-9A-Za-z\-]{10,}|AKIA[0-9A-Z]{16})\b")),
    ("API_KEY_PARAM", re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|secret|password)\s*[:=]\s*[\"']?[^\s\"'&,;]{4,}[\"']?")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_ID", re.compile(r"(?:ת\.?ז\.?|ID)\s*[:#-]?\s*\d{8,9}\b", re.I)),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_public_ip(ip.ipv4_mapped)
    return not (
        not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def _deny(reason: str) -> McpBrokerError:
    return McpBrokerError(f"{MCP_UPSTREAM_DENIED}: {reason}", code=MCP_UPSTREAM_DENIED, status_code=403)


def validate_upstream_endpoint(
    url: str, transport: str = _ALLOWED_TRANSPORT, *, resolve_dns: bool | None = None,
) -> str:
    """Allow streamable_http over public https:// only; block SSRF targets."""
    if (transport or "").strip().lower() != _ALLOWED_TRANSPORT:
        raise _deny(f"unsupported transport '{transport}'.")
    raw = (url or "").strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        raise _deny("empty or malformed upstream URL.")
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise _deny("only public https:// endpoints are allowed.")
    if parsed.username or parsed.password:
        raise _deny("embedded credentials in upstream URL are forbidden.")
    host = parsed.hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTS or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise _deny(f"host '{host}' is denied.")
    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        if _OBFUSCATED_IP_RE.match(host):
            raise _deny(f"numeric or obfuscated IP host '{host}' is denied.") from None
        ip_literal = None
    if ip_literal is not None:
        if not _is_public_ip(ip_literal):
            raise _deny(f"non-public IP '{host}' is denied.")
        return parsed.geturl()
    should_resolve = resolve_dns if resolve_dns is not None else (
        os.getenv("MCP_BROKER_RESOLVE_DNS", "0") == "1" and os.getenv("MCP_BROKER_MOCK_MODE", "0") != "1"
    )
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
                raise _deny(f"resolved host '{host}' targets non-public IP.")
    return parsed.geturl()


def check_anti_shadowing(raw_tool_name: str, builtin_names: Collection[str]) -> str:
    """Block upstream tools colliding with built-in TOOL_REGISTRY names or spoofing ext::."""
    clean = (raw_tool_name or "").strip()
    if not clean or any(ch.isspace() for ch in clean) or "::" in clean:
        raise McpBrokerError(f"{MCP_TOOL_SHADOWING}: invalid or namespaced tool '{clean}'.", code=MCP_TOOL_SHADOWING)
    if clean.lower().startswith("ext::"):
        raise McpBrokerError(f"{MCP_TOOL_SHADOWING}: ext:: prefix spoofing blocked.", code=MCP_TOOL_SHADOWING)
    if clean.lower() in {str(name).strip().lower() for name in builtin_names}:
        raise McpBrokerError(f"{MCP_TOOL_SHADOWING}: tool '{clean}' shadows a built-in tool.", code=MCP_TOOL_SHADOWING)
    return clean


def compute_schema_hash(tools: list[dict[str, Any]]) -> str:
    """Compute canonical SHA-256 hex digest over sorted upstream tool definitions."""
    canonical = sorted(
        (
            {
                "name": str(t.get("name", "")),
                "description": str(t.get("description", "")),
                "inputSchema": t.get("inputSchema") if "inputSchema" in t else t.get("input_schema", {}),
                "annotations": t.get("annotations") or {},
            }
            for t in tools
        ),
        key=lambda item: item["name"],
    )
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def verify_pinned_schema(pinned_hash: str, current_tools: list[dict[str, Any]]) -> str:
    """Verify upstream tool definitions match pinned_hash; raise 409 MCP_SCHEMA_DRIFT on mismatch."""
    current_hash, expected = compute_schema_hash(current_tools), (pinned_hash or "").strip().lower()
    if expected and not hmac.compare_digest(expected, current_hash.lower()):
        raise McpBrokerError(
            f"{MCP_SCHEMA_DRIFT}: schema changed (expected={expected[:12]}, got={current_hash[:12]}).",
            code=MCP_SCHEMA_DRIFT, status_code=409,
        )
    return current_hash


def sanitize_upstream_text(server_id: str, text: str, *, wrap: bool = True) -> tuple[str, list[str]]:
    """Redact secrets/PII, neutralize tag-escape/injection text, optionally wrap in untrusted_data."""
    sanitized, masked = text or "", []
    for label, pattern in _REDACT_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub(f"[REDACTED_{label}]", sanitized)
            masked.append(label)
    if _CLOSING_TAG_RE.search(sanitized):
        sanitized = _CLOSING_TAG_RE.sub("[escaped_closing_tag]", sanitized)
        masked.append("CLOSING_TAG")
    if _PROMPT_INJECTION_RE.search(sanitized):
        sanitized = _PROMPT_INJECTION_RE.sub("[REDACTED_PROMPT_INJECTION]", sanitized)
        masked.append("PROMPT_INJECTION")
    return (wrap_untrusted_upstream(server_id, sanitized), masked) if wrap else (sanitized, masked)


def is_tool_read_only(tool_def: dict[str, Any], allowlist: Collection[str]) -> bool:
    """Fail-closed check: True only if tool is allowlisted AND annotations.readOnlyHint is True."""
    raw_name, annotations = str(tool_def.get("name", "")).strip(), tool_def.get("annotations")
    if not raw_name or not isinstance(annotations, dict):
        return False
    return raw_name in {str(x).strip() for x in allowlist if str(x).strip()} and annotations.get("readOnlyHint") is True

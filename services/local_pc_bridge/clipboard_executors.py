"""Zero-Trust volatile clipboard executor with secret blocking and TTL expiration."""

from __future__ import annotations

import hashlib
import re
import time
from typing import Any

from services.ops_agent_service.guardrails import mask_pii_and_secrets
from shared.schemas_clipboard import (
    DEFAULT_CLIPBOARD_TTL_SECONDS,
    MAX_CLIPBOARD_CHARS,
    ClipboardResult,
)

_SECRET_PATTERNS = re.compile(
    r"(?:"
    r"sk-[A-Za-z0-9_-]{12,}"
    r"|ghp_[A-Za-z0-9]{12,}"
    r"|github_pat_[A-Za-z0-9_]{12,}"
    r"|AIza[0-9A-Za-z_-]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|-----BEGIN\s+(?:RSA\s+|EC\s+|OPENSSH\s+)?PRIVATE\s+KEY-----"
    r"|Bearer\s+[A-Za-z0-9._-]{20,}"
    r")",
    re.IGNORECASE,
)


def contains_raw_secret(text: str) -> bool:
    """Detect raw API keys, private keys, or bearer tokens that must never be relayed."""
    return bool(_SECRET_PATTERNS.search(text or ""))


def _sha_prefix(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:12] if text else ""


class VolatileClipboardStore:
    """In-memory TTL-only clipboard relay buffer (never persists to disk or DB)."""

    def __init__(self) -> None:
        self._text: str = ""
        self._expires_at: float = 0.0
        self._ttl: int = DEFAULT_CLIPBOARD_TTL_SECONDS

    def set(self, text: str, *, ttl_seconds: int = DEFAULT_CLIPBOARD_TTL_SECONDS) -> None:
        self._ttl = max(10, min(int(ttl_seconds), 3600))
        self._text = text
        self._expires_at = time.monotonic() + self._ttl

    def get(self) -> str:
        if self._text and time.monotonic() > self._expires_at:
            self.clear()
        return self._text

    def clear(self) -> None:
        self._text = ""
        self._expires_at = 0.0


_DEFAULT_STORE = VolatileClipboardStore()


def get_clipboard_text(
    *,
    store: VolatileClipboardStore | None = None,
    source_device: str = "pc",
    target_device: str = "telegram",
) -> ClipboardResult:
    """Read buffered clipboard text, redacting any PII/secrets on read."""
    buf = store if store is not None else _DEFAULT_STORE
    raw = buf.get()
    if not raw:
        return ClipboardResult(
            ok=True,
            action="get",
            status="empty",
            source_device=source_device,  # type: ignore[arg-type]
            target_device=target_device,  # type: ignore[arg-type]
            text="",
            char_count=0,
            detail="clipboard_empty_or_expired",
        )
    if contains_raw_secret(raw):
        return ClipboardResult(
            ok=False,
            action="get",
            status="blocked",
            source_device=source_device,  # type: ignore[arg-type]
            target_device=target_device,  # type: ignore[arg-type]
            char_count=len(raw),
            redacted=True,
            sha256_prefix=_sha_prefix(raw),
            error="secret_detected",
            detail="Blocked raw secret in clipboard buffer.",
        )
    masked, redacted_flag = mask_pii_and_secrets(raw)
    was_redacted = bool(redacted_flag) or (masked != raw)
    return ClipboardResult(
        ok=True,
        action="get",
        status="ok",
        source_device=source_device,  # type: ignore[arg-type]
        target_device=target_device,  # type: ignore[arg-type]
        text=masked,
        char_count=len(masked),
        redacted=was_redacted,
        sha256_prefix=_sha_prefix(raw),
    )


def set_clipboard_text(
    text: str,
    *,
    dry_run: bool = False,
    ttl_seconds: int = DEFAULT_CLIPBOARD_TTL_SECONDS,
    store: VolatileClipboardStore | None = None,
    source_device: str = "telegram",
    target_device: str = "pc",
) -> ClipboardResult:
    """Validate and buffer clipboard text with strict secret blocking and size ceiling."""
    raw = str(text or "")
    if len(raw) > MAX_CLIPBOARD_CHARS:
        return ClipboardResult(
            ok=False,
            action="set",
            status="blocked",
            source_device=source_device,  # type: ignore[arg-type]
            target_device=target_device,  # type: ignore[arg-type]
            char_count=len(raw),
            error="text_too_large",
            detail=f"Clipboard text exceeds {MAX_CLIPBOARD_CHARS} chars.",
        )
    if contains_raw_secret(raw):
        return ClipboardResult(
            ok=False,
            action="set",
            status="blocked",
            source_device=source_device,  # type: ignore[arg-type]
            target_device=target_device,  # type: ignore[arg-type]
            char_count=len(raw),
            redacted=True,
            sha256_prefix=_sha_prefix(raw),
            error="secret_detected",
            detail="Refused to store/relay raw API key, private key, or bearer token.",
        )
    masked, redacted_flag = mask_pii_and_secrets(raw)
    was_redacted = bool(redacted_flag) or (masked != raw)
    if dry_run:
        return ClipboardResult(
            ok=True,
            action="set",
            status="dry_run",
            source_device=source_device,  # type: ignore[arg-type]
            target_device=target_device,  # type: ignore[arg-type]
            char_count=len(masked),
            redacted=was_redacted,
            sha256_prefix=_sha_prefix(raw),
            ttl_seconds=ttl_seconds,
            detail="dry_run_ready",
        )
    buf = store if store is not None else _DEFAULT_STORE
    buf.set(masked, ttl_seconds=ttl_seconds)
    return ClipboardResult(
        ok=True,
        action="set",
        status="ok",
        source_device=source_device,  # type: ignore[arg-type]
        target_device=target_device,  # type: ignore[arg-type]
        char_count=len(masked),
        redacted=was_redacted,
        sha256_prefix=_sha_prefix(raw),
        ttl_seconds=ttl_seconds,
        detail="stored_in_volatile_ttl_buffer",
    )


def build_clipboard_snapshot(store: VolatileClipboardStore | None = None) -> dict[str, Any]:
    """Return non-sensitive metadata about the volatile clipboard buffer."""
    buf = store if store is not None else _DEFAULT_STORE
    val = buf.get()
    return {"has_content": bool(val), "char_count": len(val), "ttl_seconds": buf._ttl}

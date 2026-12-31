"""SSRF-safe HTTPS URL validation, size guard, PII/secret redaction, and injection guard (Phase 43)."""

from __future__ import annotations

from typing import Any

from shared.brain_guard import (
    BRAIN_UNTRUSTED_SOURCE,
    sanitize_and_redact_brain_text,
    wrap_untrusted_brain_text,
)
from shared.brain_guard import (
    validate_brain_source_url as _validate_url,
)
from shared.schemas_phase43_second_brain import (
    BRAIN_INVALID_INPUT,
    BRAIN_SOURCE_DENIED,
    MAX_SOURCE_BYTES,
    SecondBrainError,
)


def validate_brain_source_url(url: str, *, resolve_dns: bool | None = None) -> str:
    """Allow public https:// URLs on port 443 only; raises 403 SecondBrainError on denial."""
    try:
        return _validate_url(url, resolve_dns=resolve_dns)
    except ValueError as exc:
        raise SecondBrainError(str(exc), code=BRAIN_SOURCE_DENIED, status_code=403) from exc


def redact_brain_text(text: str) -> tuple[str, list[str]]:
    """Redact secrets, PII, Israeli IDs, closing tags, and prompt-injection payloads."""
    return sanitize_and_redact_brain_text(text)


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

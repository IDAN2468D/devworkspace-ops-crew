"""Constant-time HMAC-SHA256 webhook verifiers and anti-replay protection."""

from __future__ import annotations

import hashlib
import hmac
import math
import re
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, cast

from shared.schemas_phase19 import WebhookProvider, WebhookVerifyResult

SUPPORTED_PROVIDERS: tuple[WebhookProvider, ...] = (
    "github",
    "gmail",
    "alertmanager",
    "whatsapp",
)
MAX_REPLAY_WINDOW_SECONDS = 300

PROVIDER_SIGNATURE_HEADERS: dict[WebhookProvider, tuple[str, ...]] = {
    "github": ("x-hub-signature-256",),
    "gmail": ("x-gmail-signature", "x-hub-signature-256"),
    "alertmanager": ("x-alertmanager-signature", "x-hub-signature-256"),
    "whatsapp": ("x-hub-signature-256",),
}
PROVIDER_TIMESTAMP_HEADERS: dict[WebhookProvider, tuple[str, ...]] = {
    "github": ("x-webhook-timestamp",),
    "gmail": ("x-webhook-timestamp", "x-gmail-timestamp"),
    "alertmanager": ("x-webhook-timestamp", "x-alertmanager-timestamp"),
    "whatsapp": ("x-webhook-timestamp", "x-whatsapp-timestamp"),
}


def wrap_untrusted_data(content: str, source: str) -> str:
    """Wrap external webhook content in escaped <untrusted_data> delimiters."""
    safe_source = re.sub(r"[^a-zA-Z0-9_.:-]", "_", (source or "webhook").strip()) or "webhook"
    escaped = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", content or "", flags=re.I)
    return f'<untrusted_data source="{safe_source}">\n{escaped}\n</untrusted_data>'


def compute_hmac_signature(body: bytes, secret: str) -> str:
    """Compute canonical sha256=<hex> HMAC-SHA256 signature over raw request bytes."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def parse_webhook_timestamp(raw_ts: str | None) -> int | None:
    """Parse unix epoch seconds or ISO-8601 timestamp into integer UTC epoch seconds."""
    if not raw_ts or not raw_ts.strip():
        return None
    text = raw_ts.strip()
    try:
        numeric = float(text)
        if not math.isfinite(numeric) or numeric < 0:
            return None
        return int(numeric)
    except ValueError:
        pass
    try:
        iso_text = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(iso_text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp())
    except ValueError:
        return None


def _first_header(lower_headers: Mapping[str, str], names: tuple[str, ...]) -> tuple[str | None, str | None]:
    for name in names:
        value = lower_headers.get(name)
        if value is not None and value.strip():
            return name, value.strip()
    return None, None


def verify_provider_signature(
    provider: str,
    body: bytes,
    headers: Mapping[str, str],
    *,
    secret: str,
    max_skew_seconds: int = MAX_REPLAY_WINDOW_SECONDS,
    now: float | None = None,
    require_signature: bool = True,
    require_timestamp: bool = True,
) -> WebhookVerifyResult:
    """Verify provider webhook with constant-time HMAC-SHA256 and <=300s replay window."""
    prov_raw = (provider or "").strip().lower()
    if prov_raw not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unsupported webhook provider: {prov_raw}")
    prov = cast(WebhookProvider, prov_raw)

    lower_headers = {k.lower(): v for k, v in headers.items()}
    sig_name, sig_value = _first_header(lower_headers, PROVIDER_SIGNATURE_HEADERS[prov])
    ts_name, ts_raw = _first_header(lower_headers, PROVIDER_TIMESTAMP_HEADERS[prov])
    parsed_ts = parse_webhook_timestamp(ts_raw)
    current_ts = int(time.time() if now is None else now)
    effective_window = min(max(1, int(max_skew_seconds)), MAX_REPLAY_WINDOW_SECONDS)

    if not secret:
        if require_signature:
            return WebhookVerifyResult(
                valid=False, provider=prov, reason="missing_provider_secret", signature_header=sig_name
            )
        return WebhookVerifyResult(
            valid=True, provider=prov, reason="signature_check_disabled", signature_header=sig_name
        )

    if not sig_value or not sig_value.startswith("sha256="):
        return WebhookVerifyResult(
            valid=False, provider=prov, reason="missing_or_malformed_signature", signature_header=sig_name
        )

    expected = compute_hmac_signature(body, secret)
    if not hmac.compare_digest(expected, sig_value):
        return WebhookVerifyResult(
            valid=False, provider=prov, reason="invalid_hmac_signature", signature_header=sig_name
        )

    if ts_raw is None:
        if require_timestamp:
            return WebhookVerifyResult(
                valid=False, provider=prov, reason="missing_timestamp_header", signature_header=sig_name
            )
        return WebhookVerifyResult(valid=True, provider=prov, reason="ok", signature_header=sig_name)

    if parsed_ts is None:
        return WebhookVerifyResult(
            valid=False, provider=prov, reason=f"invalid_timestamp_header:{ts_name}", signature_header=sig_name
        )

    skew = abs(current_ts - parsed_ts)
    if skew > effective_window:
        return WebhookVerifyResult(
            valid=False,
            provider=prov,
            reason=f"timestamp_outside_replay_window:{skew}s>{effective_window}s",
            signature_header=sig_name,
            timestamp=parsed_ts,
            skew_seconds=skew,
        )

    return WebhookVerifyResult(
        valid=True,
        provider=prov,
        reason="ok",
        signature_header=sig_name,
        timestamp=parsed_ts,
        skew_seconds=skew,
    )


def extract_delivery_id(
    provider: str,
    headers: Mapping[str, str],
    payload: dict[str, Any],
    body: bytes,
) -> str:
    """Resolve deterministic delivery ID keyed per provider for deduplication."""
    lower = {k.lower(): v for k, v in headers.items()}
    for hdr in ("x-github-delivery", "x-webhook-delivery", "x-delivery-id"):
        if lower.get(hdr, "").strip():
            return lower[hdr].strip()
    message = payload.get("message")
    if isinstance(message, dict) and message.get("messageId"):
        return str(message["messageId"]).strip()
    for field in ("delivery_id", "id", "event_id"):
        if payload.get(field):
            return str(payload[field]).strip()
    entry = payload.get("entry")
    if isinstance(entry, list) and entry and isinstance(entry[0], dict) and entry[0].get("id"):
        return str(entry[0]["id"]).strip()
    digest = hashlib.sha256(f"{provider}:".encode() + body).hexdigest()[:24]
    return f"sha256:{digest}"

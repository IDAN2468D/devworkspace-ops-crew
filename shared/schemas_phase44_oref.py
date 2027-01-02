"""Pydantic v2 schemas, SSRF allowlist, BOM-safe parser, and errors for Phase 44 — Pikud HaOref Alerts."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

OREF_ALERTS_URL = "https://www.oref.org.il/warningMessages/alert/Alerts.json"
OREF_HISTORY_URL = "https://www.oref.org.il/warningMessages/alert/History/AlertsHistory.json"
OREF_ALLOWED_URLS: frozenset[str] = frozenset({OREF_ALERTS_URL, OREF_HISTORY_URL})
OREF_UNTRUSTED_SOURCE = "oref_alerts"
OREF_SUBSCRIBE_ACTION = "oref_subscribe_city"
OREF_UNSUBSCRIBE_ACTION = "oref_unsubscribe_city"

OREF_SOURCE_DENIED = "OREF_SOURCE_DENIED"
OREF_UPSTREAM_UNAVAILABLE = "OREF_UPSTREAM_UNAVAILABLE"
OREF_INVALID_INPUT = "OREF_INVALID_INPUT"
FORBIDDEN = "FORBIDDEN"

OREF_ERROR_STATUS: dict[str, int] = {
    OREF_SOURCE_DENIED: 403,
    OREF_UPSTREAM_UNAVAILABLE: 503,
    OREF_INVALID_INPUT: 400,
    FORBIDDEN: 403,
}

OREF_READ_ACTIONS: frozenset[str] = frozenset({"active", "history", "status", "list_subscriptions"})
OREF_WRITE_ACTIONS: frozenset[str] = frozenset({"propose_subscribe", "propose_unsubscribe"})
OREF_ALLOWED_ACTIONS: frozenset[str] = OREF_READ_ACTIONS | OREF_WRITE_ACTIONS

SAFETY_DISCLAIMER = (
    "התראות אלו נאספות מ-API לא-רשמי ואינן תחליף למערכת ההתרעה הרשמית של פיקוד העורף "
    "(Unofficial feed — always rely on the official Home Front Command app and sirens for life safety)."
)


class OrefAlertError(Exception):
    """Typed Phase 44 error carrying machine-readable code and HTTP status."""

    def __init__(self, message: str, *, code: str = OREF_INVALID_INPUT, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code if status_code is not None else OREF_ERROR_STATUS.get(code, 400)


def validate_oref_url(url: str) -> str:
    """Strictly allow only official Pikud HaOref HTTPS JSON endpoints."""
    cleaned = (url or "").strip()
    if cleaned not in OREF_ALLOWED_URLS:
        raise OrefAlertError(
            f"{OREF_SOURCE_DENIED}: URL '{cleaned}' is not in OREF_ALLOWED_URLS.",
            code=OREF_SOURCE_DENIED,
            status_code=403,
        )
    return cleaned


def wrap_untrusted_oref(content: str, source: str = OREF_UNTRUSTED_SOURCE) -> str:
    """Escape closing tags and wrap external Pikud HaOref text inside <untrusted_data>."""
    safe_src = re.sub(r"[^a-zA-Z0-9_.:-]", "_", source) or OREF_UNTRUSTED_SOURCE
    escaped = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", content or "", flags=re.I)
    return f'<untrusted_data source="{safe_src}">\n{escaped}\n</untrusted_data>'


def parse_oref_json_bytes(raw: bytes) -> dict[str, Any] | list[dict[str, Any]] | None:
    """Decode UTF-8 (with optional BOM) Pikud HaOref payload; empty body returns None."""
    if not raw:
        return None
    text = raw.decode("utf-8-sig").strip()
    if not text or len(text) <= 1:
        return None
    data = json.loads(text)
    if isinstance(data, (dict, list)):
        return data
    raise ValueError("Unexpected Oref payload type")


def normalize_cities(raw: str | list[str] | None) -> list[str]:
    """Normalize comma-separated or list city filters, preserving '*' wildcard."""
    if raw is None:
        return ["*"]
    items = raw.split(",") if isinstance(raw, str) else raw
    cleaned = list(dict.fromkeys(str(item).strip() for item in items if str(item).strip()))
    return cleaned or ["*"]


class OrefAlert(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(..., min_length=1, max_length=128)
    cat: str = Field(default="1", max_length=16)
    title: str = Field(default="", max_length=256)
    desc: str = Field(default="", max_length=1024)
    cities: list[str] = Field(default_factory=list)
    alert_date: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    untrusted_data: str = ""
    source: str = "live"


class OrefStatusResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    service: str = "oref-alerts-service"
    status: str = "ok"
    poller_state: Literal["idle", "running", "degraded", "offline_fallback"] = "idle"
    mode: Literal["live", "offline_fallback"] = "offline_fallback"
    live_enabled: bool = False
    last_poll_at: str | None = None
    last_error_code: str | None = None
    last_error: str | None = None
    active_count: int = 0
    history_count: int = 0
    dedup_cache_size: int = 0
    target_cities: list[str] = Field(default_factory=lambda: ["*"])
    safety_disclaimer: str = SAFETY_DISCLAIMER


class OrefSubscriptionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    city: str = Field(..., min_length=1, max_length=128)


class OrefToolResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ok: bool = True
    action: str
    mode: str = "offline_fallback"
    status_code: int = 200
    error_code: str | None = None
    message: str = ""
    read_only: bool = True
    executed_write: bool = False
    active: bool = False
    alerts: list[OrefAlert] = Field(default_factory=list)
    subscriptions: list[str] = Field(default_factory=list)
    poller_status: dict[str, Any] | None = None
    risk_level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] | None = None
    hitl_action_type: str | None = None
    dry_run_preview: dict[str, Any] | None = None
    untrusted_data: str | None = None
    safety_disclaimer: str = SAFETY_DISCLAIMER

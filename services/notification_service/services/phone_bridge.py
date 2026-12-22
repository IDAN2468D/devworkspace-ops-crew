"""HTTPS MacroDroid webhook client and safe Deep-Link catalog for Android app launching."""

from __future__ import annotations

import re
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

DEFAULT_ANDROID_APPS: dict[str, str] = {
    "waze": "https://waze.com/ul",
    "whatsapp": "https://wa.me/",
    "spotify": "https://open.spotify.com/",
    "youtube": "https://m.youtube.com/",
    "maps": "https://maps.google.com/",
    "gmail": "https://mail.google.com/",
    "calendar": "https://calendar.google.com/",
    "camera": "https://play.google.com/store/apps/details?id=com.google.android.GoogleCamera",
    "clock": "https://play.google.com/store/apps/details?id=com.google.android.deskclock",
}

_APP_KEY_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_DEFAULT_TIMEOUT_SECONDS = 5.0
_MAX_TIMEOUT_SECONDS = 10.0


def sanitize_android_app_key(app_key: str) -> str:
    """Normalize and validate an Android app key against safe identifier characters."""
    cleaned = (app_key or "").strip().lower()
    if not _APP_KEY_RE.match(cleaned):
        raise ValueError(f"Invalid Android app key: '{app_key}'.")
    return cleaned


def validate_webhook_url(url: str) -> str:
    """Enforce strictly HTTPS webhook URLs without embedded credentials."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("PHONE_BRIDGE_WEBHOOK_URL cannot be empty.")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError("PHONE_BRIDGE_WEBHOOK_URL must use https:// with a valid host.")
    if parsed.username or parsed.password:
        raise ValueError("PHONE_BRIDGE_WEBHOOK_URL must not contain embedded credentials.")
    return cleaned


def parse_allowed_android_apps(raw_csv: str) -> dict[str, str]:
    """Parse PHONE_ALLOWED_APPS CSV as a strict subset of DEFAULT_ANDROID_APPS."""
    cleaned_csv = (raw_csv or "").strip()
    if not cleaned_csv:
        return dict(DEFAULT_ANDROID_APPS)
    return {
        key: DEFAULT_ANDROID_APPS[key]
        for item in cleaned_csv.split(",")
        if (key := item.strip().lower()) in DEFAULT_ANDROID_APPS
    }


def build_deep_link_markup(app_key: str, deep_link: str) -> dict[str, Any]:
    """Build a Telegram InlineKeyboardMarkup pointing to an allowlisted https:// Deep Link."""
    clean_url = validate_webhook_url(deep_link)
    return {"inline_keyboard": [[{"text": f"📲 פתח {app_key} בטלפון", "url": clean_url}]]}


def _redact_secret(text: str, secret: str) -> str:
    return text.replace(secret, "[REDACTED]") if secret else text


class PhoneBridgeClientProtocol(Protocol):
    """Protocol implemented by live and in-memory Android bridge clients."""

    async def launch_app(self, app_key: str) -> dict[str, Any]: ...


class PhoneBridgeClient:
    """Async HTTPS client for triggering MacroDroid app-launch webhooks on Android."""

    def __init__(self, webhook_url: str, token: str = "", timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS) -> None:
        self.webhook_url = validate_webhook_url(webhook_url)
        self._token = (token or "").strip()
        self.timeout_seconds = min(max(0.5, float(timeout_seconds)), _MAX_TIMEOUT_SECONDS)

    async def launch_app(self, app_key: str) -> dict[str, Any]:
        """Trigger the configured HTTPS MacroDroid webhook for an allowlisted app key."""
        clean_key = sanitize_android_app_key(app_key)
        headers = {"X-Phone-Bridge-Token": self._token} if self._token else {}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(
                    self.webhook_url, params={"app": clean_key}, json={"app": clean_key}, headers=headers
                )
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            return {
                "ok": False, "mode": "webhook", "app": clean_key,
                "error": "webhook_request_failed", "detail": _redact_secret(str(exc), self._token),
            }
        return {"ok": True, "mode": "webhook", "app": clean_key, "status_code": resp.status_code}


class InMemoryPhoneBridgeClient:
    """Offline mock client recording Android app launches for tests and dry-runs."""

    def __init__(self) -> None:
        self.launched_apps: list[str] = []

    async def launch_app(self, app_key: str) -> dict[str, Any]:
        clean_key = sanitize_android_app_key(app_key)
        self.launched_apps.append(clean_key)
        return {"ok": True, "mode": "mock", "app": clean_key, "status_code": 200}

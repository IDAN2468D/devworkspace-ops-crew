"""Natural-language Android Phone Ops Agent (MacroDroid HTTPS webhook + Deep-Link fallback)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import httpx
from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.config import get_ops_settings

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

HEBREW_APP_ALIASES: dict[str, str] = {
    "ווייז": "waze",
    "וייז": "waze",
    "וואטסאפ": "whatsapp",
    "ווטסאפ": "whatsapp",
    "ספוטיפיי": "spotify",
    "יוטיוב": "youtube",
    "מפות": "maps",
    "ג'ימייל": "gmail",
    "גימייל": "gmail",
    "יומן": "calendar",
    "מצלמה": "camera",
    "שעון": "clock",
}

PHONE_OPS_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "בטלפון",
    "בסמארטפון",
    "באנדרואיד",
    "בנייד",
    "בפלאפון",
    "טלפון",
    "סמארטפון",
    "אנדרואיד",
    "ווייז",
    "וייז",
    "waze",
    "android",
    "smartphone",
    "on my phone",
    "on phone",
)

_APP_KEY_RE = re.compile(r"^[a-z0-9_-]{1,32}$")


def is_phone_ops_prompt(prompt: str) -> bool:
    """Return True when the prompt targets launching or listing Android smartphone apps."""
    lowered = f" {(prompt or '').strip().lower()} "
    return any(kw in lowered for kw in PHONE_OPS_DOMAIN_KEYWORDS)


def normalize_android_app(raw_name: str) -> str:
    """Map Hebrew or English app names into canonical allowlist keys."""
    cleaned = (raw_name or "").strip().lower()
    mapped = HEBREW_APP_ALIASES.get(cleaned, cleaned)
    if not _APP_KEY_RE.match(mapped):
        raise ValueError(f"Invalid Android app key: '{raw_name}'.")
    return mapped


def _allowed_android_apps() -> dict[str, str]:
    raw = (get_ops_settings().phone_allowed_apps or "").strip()
    if not raw:
        return dict(DEFAULT_ANDROID_APPS)
    return {
        key: DEFAULT_ANDROID_APPS[key]
        for item in raw.split(",")
        if (key := item.strip().lower()) in DEFAULT_ANDROID_APPS
    }


def _validate_https_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("PHONE_BRIDGE_WEBHOOK_URL must use https:// without embedded credentials.")
    return url.strip()


def phone_list_allowed_apps() -> dict[str, Any]:
    """List allowlisted Android apps supported for Telegram natural-language launching."""
    apps = _allowed_android_apps()
    return {"ok": True, "apps": sorted(apps.keys()), "count": len(apps)}


def phone_launch_android_app(app_name: str) -> dict[str, Any]:
    """Launch an allowlisted Android app via MacroDroid HTTPS webhook or return a safe Deep Link."""
    key = normalize_android_app(app_name)
    apps = _allowed_android_apps()
    if key not in apps:
        return {"ok": False, "error": "app_not_allowed", "app": key, "allowed_apps": sorted(apps.keys())}
    cfg = get_ops_settings()
    webhook_url = (cfg.phone_bridge_webhook_url or "").strip()
    if not webhook_url:
        return {"ok": True, "mode": "deep_link_fallback", "app": key, "deep_link": apps[key]}
    safe_url = _validate_https_url(webhook_url)
    token = (cfg.phone_bridge_token or "").strip()
    headers = {"X-Phone-Bridge-Token": token} if token else {}
    try:
        resp = httpx.post(safe_url, params={"app": key}, json={"app": key}, headers=headers, timeout=5.0)
        resp.raise_for_status()
        return {"ok": True, "mode": "webhook", "app": key, "status_code": resp.status_code}
    except httpx.HTTPError as exc:
        detail = str(exc).replace(token, "[REDACTED]") if token else str(exc)
        return {"ok": False, "mode": "webhook", "app": key, "error": "webhook_request_failed", "detail": detail}


def build_phone_ops_agent(model: Gemini) -> Agent:
    """Build specialist Android Phone Ops Agent for natural-language Telegram app launches."""
    return Agent(
        name="AndroidPhoneOpsAgent",
        role="Android smartphone app launcher via MacroDroid HTTPS webhook and Deep-Link fallback",
        model=model,
        tools=[phone_list_allowed_apps, phone_launch_android_app],
        instructions=[
            "You launch allowlisted Android apps on the user's smartphone using phone_launch_android_app.",
            "Always call phone_launch_android_app (or phone_list_allowed_apps) directly; never guess or reuse stale status.",
            "If mode is 'webhook', confirm the app was triggered automatically on Android.",
            "If mode is 'deep_link_fallback', present the returned deep_link clearly so the user can tap it to open the app.",
            "Reply concisely in Hebrew while keeping app names and URLs clear.",
        ],
        markdown=True,
    )


__all__ = [
    "DEFAULT_ANDROID_APPS",
    "HEBREW_APP_ALIASES",
    "PHONE_OPS_DOMAIN_KEYWORDS",
    "build_phone_ops_agent",
    "is_phone_ops_prompt",
    "normalize_android_app",
    "phone_launch_android_app",
    "phone_list_allowed_apps",
]

"""Opt-in shelter routine step runner calling local-pc-bridge with HMAC (Phase 45)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx

from services.local_pc_bridge.security_guard import compute_bridge_hmac
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER

logger = logging.getLogger(__name__)
SHELTER_TIMEOUT_SECONDS = 4.0


def is_shelter_macro_eligible(event_payload: dict[str, Any], *, enabled: bool) -> bool:
    """Return True only when opt-in is enabled and the event is a critical non-pre-alert threat."""
    if not enabled:
        return False
    if event_payload.get("is_pre_alert") or event_payload.get("is_all_clear"):
        return False
    category = str(event_payload.get("threat_category") or "").strip().lower()
    if category in ("pre_alert", "pre_alert_update", "all_clear"):
        return False
    return str(event_payload.get("severity") or "").strip().lower() == "critical"


def _skipped_result(reason: str, mode: str = "disabled") -> dict[str, Any]:
    return {
        "ok": True,
        "skipped": True,
        "status": "skipped",
        "mode": mode,
        "reason": reason,
        "actions": {
            "mute_media": "skipped",
            "pause_focus_guard": "skipped",
            "desktop_toast": "skipped",
        },
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


async def execute_shelter_routine(
    *,
    cities: list[str] | None = None,
    threat_category: str = "rockets",
    is_drill: bool = False,
    dry_run: bool = False,
    enabled: bool | None = None,
    bridge_url: str | None = None,
    bridge_secret: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Dispatch HMAC-signed /pc/shelter/activate to local-pc-bridge only when opted in."""
    from services.notification_service.services.dispatcher import settings

    is_enabled = settings.oref_shelter_macro_enabled if enabled is None else enabled
    if not is_enabled:
        return _skipped_result("shelter_macro_disabled", mode="disabled")

    url_base = (settings.pc_bridge_url if bridge_url is None else bridge_url).strip().rstrip("/")
    secret = (settings.pc_bridge_secret if bridge_secret is None else bridge_secret).strip()
    if not url_base or not secret or (transport is None and not settings.pc_bridge_enabled):
        return _skipped_result("pc_bridge_unconfigured", mode="unconfigured")

    payload: dict[str, Any] = {
        "mute_media": True,
        "pause_focus_guard": True,
        "desktop_toast": True,
        "dry_run": bool(dry_run),
        "threat_category": str(threat_category or "rockets"),
        "cities": list(cities or [])[:12],
        "is_drill": bool(is_drill),
    }
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-PC-Bridge-Timestamp": ts,
        "X-PC-Bridge-Signature": compute_bridge_hmac(secret, ts, body_bytes),
    }
    try:
        async with httpx.AsyncClient(timeout=SHELTER_TIMEOUT_SECONDS, transport=transport) as client:
            resp = await client.post(f"{url_base}/pc/shelter/activate", content=body_bytes, headers=headers)
            resp.raise_for_status()
            data = resp.json() if resp.content else {}
        actions = data.get("actions") if isinstance(data, dict) and isinstance(data.get("actions"), dict) else {
            "mute_media": "executed", "pause_focus_guard": "executed", "desktop_toast": "executed",
        }
        return {
            "ok": True,
            "skipped": False,
            "status": "executed",
            "mode": "dry_run" if dry_run else "live",
            "actions": actions,
            "safety_disclaimer": SAFETY_DISCLAIMER,
        }
    except Exception as exc:
        logger.warning("Shelter routine dispatch to local-pc-bridge failed: %s", type(exc).__name__)
        return {
            "ok": False,
            "skipped": False,
            "status": "failed",
            "reason": type(exc).__name__,
            "actions": {
                "mute_media": "failed",
                "pause_focus_guard": "failed",
                "desktop_toast": "failed",
            },
            "safety_disclaimer": SAFETY_DISCLAIMER,
        }


async def restore_shelter_routine(
    *,
    dry_run: bool = False,
    enabled: bool | None = None,
    bridge_url: str | None = None,
    bridge_secret: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Dispatch HMAC-signed /pc/shelter/restore to local-pc-bridge on all-clear when opted in."""
    from services.notification_service.services.dispatcher import settings

    if not (settings.oref_shelter_macro_enabled if enabled is None else enabled):
        return _skipped_result("shelter_macro_disabled", mode="disabled")
    url_base = (settings.pc_bridge_url if bridge_url is None else bridge_url).strip().rstrip("/")
    secret = (settings.pc_bridge_secret if bridge_secret is None else bridge_secret).strip()
    if not url_base or not secret or (transport is None and not settings.pc_bridge_enabled):
        return _skipped_result("pc_bridge_unconfigured", mode="unconfigured")
    body_bytes = json.dumps({"dry_run": bool(dry_run), "unmute_media": True, "resume_focus_guard": True, "close_overlay": True}).encode("utf-8")
    ts = str(int(time.time()))
    headers = {"Content-Type": "application/json", "X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": compute_bridge_hmac(secret, ts, body_bytes)}
    try:
        async with httpx.AsyncClient(timeout=SHELTER_TIMEOUT_SECONDS, transport=transport) as client:
            resp = await client.post(f"{url_base}/pc/shelter/restore", content=body_bytes, headers=headers)
            resp.raise_for_status()
            data = resp.json() if resp.content else {}
        return {"ok": True, "restored": True, "actions": data.get("actions", {}), "safety_disclaimer": SAFETY_DISCLAIMER}
    except Exception as exc:
        logger.warning("Shelter restore dispatch failed: %s", type(exc).__name__)
        return {"ok": False, "restored": False, "reason": type(exc).__name__, "safety_disclaimer": SAFETY_DISCLAIMER}


__all__ = ["SHELTER_TIMEOUT_SECONDS", "execute_shelter_routine", "is_shelter_macro_eligible", "restore_shelter_routine"]

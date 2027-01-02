"""Opt-in Home Assistant / outbound HTTPS webhook with strict SSRF guard (Phase 45)."""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
import threading
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from shared.schemas_phase45_oref import OREF_WEBHOOK_DENIED, OREF_WEBHOOK_FAILED, SAFETY_DISCLAIMER
from shared.schemas_phase47_oref import resolve_scene_metadata

logger = logging.getLogger(__name__)
MAX_WEBHOOK_TIMEOUT_SECONDS = 3.0
IpResolver = Callable[[str], list[str]]

_METRICS_LOCK = threading.Lock()
_oref_webhook_denied_total = 0
_oref_ha_webhook_total: dict[str, int] = {"ok": 0, "error": 0, "denied": 0}


def _inc_metric(result: str) -> None:
    global _oref_webhook_denied_total
    with _METRICS_LOCK:
        _oref_ha_webhook_total[result] = _oref_ha_webhook_total.get(result, 0) + 1
        if result == "denied":
            _oref_webhook_denied_total += 1


def get_oref_webhook_metrics() -> dict[str, Any]:
    """Return a thread-safe snapshot of outbound Oref webhook counters."""
    with _METRICS_LOCK:
        return {"oref_webhook_denied_total": _oref_webhook_denied_total, "oref_ha_webhook_total": dict(_oref_ha_webhook_total)}


def reset_oref_webhook_metrics() -> None:
    """Reset webhook counters (intended for deterministic unit tests)."""
    global _oref_webhook_denied_total
    with _METRICS_LOCK:
        _oref_webhook_denied_total = 0
        _oref_ha_webhook_total = {"ok": 0, "error": 0, "denied": 0}


def render_webhook_metrics_prometheus() -> str:
    """Render Prometheus text exposition lines for Oref outbound webhook metrics."""
    snap = get_oref_webhook_metrics()
    lines = [
        "# HELP oref_webhook_denied_total Outbound Oref webhooks blocked by SSRF guard.",
        "# TYPE oref_webhook_denied_total counter",
        f"oref_webhook_denied_total {snap['oref_webhook_denied_total']}",
        "# HELP oref_ha_webhook_total Outbound Oref Home Assistant webhook deliveries by result.",
        "# TYPE oref_ha_webhook_total counter",
    ]
    lines.extend(f'oref_ha_webhook_total{{result="{k}"}} {v}' for k, v in sorted(snap["oref_ha_webhook_total"].items()))
    return "\n".join(lines) + "\n"


def parse_allowlist(raw_allowlist: str) -> set[str]:
    """Parse comma-separated host allowlist into normalized lowercase hostnames."""
    hosts: set[str] = set()
    for item in (raw_allowlist or "").split(","):
        cleaned = item.strip().lower()
        if not cleaned:
            continue
        parsed = urlparse(cleaned if "://" in cleaned else f"https://{cleaned}")
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if host:
            hosts.add(host)
    return hosts


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(
        addr.is_private or addr.is_loopback or addr.is_link_local
        or addr.is_multicast or addr.is_reserved or addr.is_unspecified
        or str(addr) == "169.254.169.254"
    )


def _default_resolve_ips(hostname: str) -> list[str]:
    infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    return list({str(info[4][0]) for info in infos if info and info[4]})


def validate_webhook_url(url: str, allowlist_raw: str, *, resolver: IpResolver | None = None) -> tuple[bool, str]:
    """Validate HTTPS scheme, allowlist membership, and block private/loopback/metadata IPs."""
    raw = (url or "").strip()
    if not raw:
        return False, "empty_webhook_url"
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        return False, "https_required"
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "missing_hostname"
    if host not in parse_allowlist(allowlist_raw):
        return False, "host_not_allowlisted"
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        try:
            ips = (resolver or _default_resolve_ips)(host)
        except Exception:
            return False, "dns_resolution_failed"
        if not ips:
            return False, "dns_resolution_empty"
    return (False, "forbidden_ip_range") if any(_is_forbidden_ip(ip) for ip in ips) else (True, "ok")


def build_ha_webhook_payload(event: str, event_payload: dict[str, Any], *, event_id: str = "", occurred_at: str = "") -> dict[str, Any]:
    """Build canonical outbound Home Assistant / webhook JSON payload."""
    is_all_clear = event == "oref.alert.cleared" or bool(event_payload.get("is_all_clear"))
    threat_cat = str(event_payload.get("threat_category") or ("all_clear" if is_all_clear else "unknown"))
    scene = resolve_scene_metadata(threat_cat, is_all_clear=is_all_clear)
    return {
        "event": event,
        "event_id": event_id or str(event_payload.get("event_id") or ""),
        "threat_category": threat_cat,
        "severity": str(event_payload.get("severity") or ("info" if is_all_clear else "warning")),
        "cities": list(event_payload.get("cities") or event_payload.get("merged_cities") or []),
        "migun_seconds": event_payload.get("migun_seconds"),
        "is_all_clear": is_all_clear,
        "is_drill": bool(event_payload.get("is_drill", False)),
        "occurred_at": occurred_at or str(event_payload.get("occurred_at") or event_payload.get("cleared_at") or ""),
        "scene_hint": scene["scene_hint"],
        "recommended_actions": scene["recommended_actions"],
        "previous_scene_restore": scene["previous_scene_restore"],
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


async def dispatch_oref_ha_webhook(
    event: str, event_payload: dict[str, Any], *, event_id: str = "", occurred_at: str = "",
    enabled: bool | None = None, url: str | None = None, allowlist: str | None = None,
    token: str | None = None, timeout_seconds: float = MAX_WEBHOOK_TIMEOUT_SECONDS,
    resolver: IpResolver | None = None, transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Deliver an opt-in outbound HTTPS webhook with strict SSRF guard and zero token leakage."""
    from services.notification_service.services.dispatcher import settings

    if not (settings.oref_webhook_enabled if enabled is None else enabled):
        return {"ok": True, "skipped": True, "reason": "webhook_disabled", "safety_disclaimer": SAFETY_DISCLAIMER}
    target_url = (settings.oref_webhook_url if url is None else url).strip()
    valid, reason = validate_webhook_url(target_url, settings.oref_webhook_allowlist if allowlist is None else allowlist, resolver=resolver)
    if not valid:
        _inc_metric("denied")
        logger.warning("Blocked Oref outbound webhook (%s): %s", OREF_WEBHOOK_DENIED, reason)
        return {"ok": False, "status_code": 403, "error_code": OREF_WEBHOOK_DENIED, "reason": reason, "safety_disclaimer": SAFETY_DISCLAIMER}

    secret = (token if token is not None else (settings.oref_webhook_token or os.getenv("OREF_WEBHOOK_TOKEN", ""))).strip()
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {secret}"} if secret else {})}
    body = build_ha_webhook_payload(event, event_payload, event_id=event_id, occurred_at=occurred_at)
    bounded_timeout = max(0.1, min(float(timeout_seconds), MAX_WEBHOOK_TIMEOUT_SECONDS))
    try:
        async with httpx.AsyncClient(timeout=bounded_timeout, follow_redirects=False, transport=transport) as client:
            resp = await client.post(target_url, json=body, headers=headers)
        if 200 <= resp.status_code < 300:
            _inc_metric("ok")
            return {"ok": True, "status_code": resp.status_code, "event": event, "event_id": body["event_id"], "safety_disclaimer": SAFETY_DISCLAIMER}
        _inc_metric("error")
        logger.warning("Oref outbound webhook returned status=%s (%s)", resp.status_code, OREF_WEBHOOK_FAILED)
        return {"ok": False, "status_code": 502, "error_code": OREF_WEBHOOK_FAILED, "upstream_status": resp.status_code, "safety_disclaimer": SAFETY_DISCLAIMER}
    except Exception as exc:
        _inc_metric("error")
        logger.warning("Oref outbound webhook failed (%s): %s", OREF_WEBHOOK_FAILED, type(exc).__name__)
        return {"ok": False, "status_code": 502, "error_code": OREF_WEBHOOK_FAILED, "reason": type(exc).__name__, "safety_disclaimer": SAFETY_DISCLAIMER}


__all__ = [
    "MAX_WEBHOOK_TIMEOUT_SECONDS", "build_ha_webhook_payload", "dispatch_oref_ha_webhook",
    "get_oref_webhook_metrics", "parse_allowlist", "render_webhook_metrics_prometheus",
    "reset_oref_webhook_metrics", "validate_webhook_url",
]

"""Read-Only Israel Post & courier package tracking with offline deterministic fallback."""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import quote

import httpx

from services.israel_lifeops_service.config import (
    MAX_HTTP_TIMEOUT_SECONDS,
    IsraelLifeOpsSettings,
    wrap_untrusted_data,
)
from shared.schemas_phase23 import ILPackageStatus, ILPackageTrackRequest

logger = logging.getLogger(__name__)


def detect_carrier(tracking_number: str) -> str:
    """Infer Israeli shipping carrier from tracking code prefix."""
    code = (tracking_number or "").strip().upper()
    if code.startswith(("RR", "EE", "CP", "IL")) or code.endswith("IL"):
        return "israel_post"
    if code.startswith("CH"):
        return "cheetah"
    if code.startswith(("1Z", "DHL")):
        return "dhl"
    if code.startswith(("FDX", "FX")):
        return "fedex"
    if code.startswith("BX"):
        return "boxit"
    return "israel_post"


def _fallback_status(req: ILPackageTrackRequest) -> ILPackageStatus:
    code = req.tracking_number.strip().upper()
    carrier = detect_carrier(code) if req.carrier == "auto" else req.carrier
    summary_text = f"Shipment {code} via {carrier} ready for pickup at Rishon LeZion Locker #42"
    return ILPackageStatus(
        tracking_number=code,
        carrier=carrier,
        status="pending_pickup",
        location="Rishon LeZion — Distribution Hub / Locker #42",
        last_updated="2026-12-21T07:30:00Z",
        pickup_code="A42",
        estimated_delivery="2026-12-21",
        events=[
            {"timestamp": "2026-12-20T14:10:00Z", "description": "Departed central sorting facility (Modiin)"},
            {"timestamp": "2026-12-21T07:30:00Z", "description": "Arrived at pickup point — ready for collection"},
        ],
        untrusted_summary=wrap_untrusted_data(summary_text, "il_packages"),
    )


def track_package(req: ILPackageTrackRequest, cfg: IsraelLifeOpsSettings) -> dict[str, Any]:
    """Track an Israeli shipment (Read-Only + offline deterministic fallback)."""
    timeout = min(max(0.5, float(cfg.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    mode_used = "offline_fallback"
    status_obj: ILPackageStatus | None = None

    if not cfg.il_lifeops_offline_fallback and cfg.il_packages_api_url:
        headers = {"Authorization": f"Bearer {cfg.il_packages_api_key}"} if cfg.il_packages_api_key else {}
        try:
            resp = httpx.get(
                f"{cfg.il_packages_api_url.rstrip('/')}/track/{quote(req.tracking_number.strip(), safe='')}",
                params={"carrier": req.carrier},
                headers=headers,
                timeout=timeout,
            )
            if resp.status_code == 200:
                body = resp.json()
                if isinstance(body, dict):
                    summary = wrap_untrusted_data(str(body.get("summary") or body.get("status") or ""), "il_packages")
                    status_obj = ILPackageStatus(**{**body, "untrusted_summary": summary})
                    mode_used = "live_packages"
        except Exception as exc:
            logger.warning("Package live lookup failed (%s); falling back to deterministic mock", exc)

    if status_obj is None:
        status_obj = _fallback_status(req)
        mode_used = "offline_fallback"

    data = status_obj.model_dump(mode="json")
    return {
        "mode": mode_used,
        "read_only": True,
        "package": data,
        "untrusted_data": wrap_untrusted_data(json.dumps(data, ensure_ascii=False), "il_packages"),
    }

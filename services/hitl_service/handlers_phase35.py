"""Phase 35A-35E HITL v2 action handlers & dry-run previews (no auto-approve/send)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import mask_israeli_id, mask_license_plate

logger = logging.getLogger(__name__)
EXECUTED_PHASE35_ACTIONS: list[dict[str, Any]] = []


def mask_phase35_pii(text: str) -> str:
    """Mask PANs, Israeli IDs, and Israeli license plates in text."""
    return mask_license_plate(mask_israeli_id(mask_pan(str(text or ""))))


def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"


def _masked_field(payload: dict[str, Any], key: str, default: str) -> str:
    raw = str(payload.get(key) or default).strip() or default
    return mask_phase35_pii(raw)


def _record_result(action_type: str, tenant_id: str, extra: dict[str, Any], summary: str) -> dict[str, Any]:
    res: dict[str, Any] = {
        "status": "executed",
        "action_type": action_type,
        "tenant_id": tenant_id,
        "hitl_approved": True,
        "allow_auto_approve": False,
        "sent": False,
        "approved_at": datetime.now(UTC).isoformat(),
        "summary": mask_phase35_pii(summary),
        **extra,
    }
    EXECUTED_PHASE35_ACTIONS.append(res)
    return res


def build_phase35_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build a PII-masked dry-run preview for Phase 35 HITL approval cards."""
    tenant_id = _tenant_id(payload)
    if action_type == "subscription_cancel_draft":
        vendor = _masked_field(payload, "vendor", "Unknown Vendor")
        return {
            "kind": "phase35_subscription_cancel_draft",
            "action_type": action_type,
            "tenant_id": tenant_id,
            "vendor": vendor,
            "allow_auto_approve": False,
            "auto_send": False,
            "summary_line": f"[Subs Hunter] אישור טיוטת ביטול עבור '{vendor}' (tenant='{tenant_id}', HIGH HITL — ללא שליחה אוטומטית)",
        }
    if action_type == "saas_plan_override":
        plan = _masked_field(payload, "target_plan", "free")
        return {
            "kind": "phase35_saas_plan_override",
            "action_type": action_type,
            "tenant_id": tenant_id,
            "target_plan": plan,
            "allow_auto_approve": False,
            "auto_send": False,
            "summary_line": f"[SaaS Billing] אישור עקיפת מסלול ל-'{plan}' (tenant='{tenant_id}', HIGH HITL — Admin בלבד)",
        }
    if action_type == "car_insurance_quote_draft":
        insurer = _masked_field(payload, "insurer", "Insurer")
        plate = mask_license_plate(str(payload.get("masked_plate") or payload.get("license_plate") or ""))
        return {
            "kind": "phase35_car_insurance_quote_draft",
            "action_type": action_type,
            "tenant_id": tenant_id,
            "insurer": insurer,
            "masked_plate": plate,
            "allow_auto_approve": False,
            "auto_send": False,
            "summary_line": f"[Vehicle Ops] אישור טיוטת מיקוח ביטוח מול '{insurer}' (tenant='{tenant_id}', MEDIUM HITL — ללא שליחה אוטומטית)",
        }
    meeting_id = _masked_field(payload, "meeting_id", "mtg_unknown")
    title = _masked_field(payload, "title", "Meeting")
    return {
        "kind": "phase35_meeting_followup_bundle",
        "action_type": action_type,
        "tenant_id": tenant_id,
        "meeting_id": meeting_id,
        "title": title,
        "allow_auto_approve": False,
        "auto_send": False,
        "summary_line": f"[Meeting Autopilot] אישור חבילת המשך לפגישה '{title}' ({meeting_id}, tenant='{tenant_id}', MEDIUM HITL)",
    }


def execute_subscription_cancel_draft(payload: dict[str, Any]) -> dict[str, Any]:
    """Record HITL approval for a subscription cancellation draft (never auto-cancels)."""
    tenant_id = _tenant_id(payload)
    vendor = _masked_field(payload, "vendor", "Unknown Vendor")
    logger.info("Executed subscription_cancel_draft (tenant=%s, vendor=%s)", tenant_id, vendor)
    return _record_result(
        "subscription_cancel_draft",
        tenant_id,
        {"vendor": vendor},
        f"טיוטת הביטול עבור '{vendor}' אושרה לעריכה/שליחה ידנית (לא בוצע ביטול אוטומטי).",
    )


def execute_saas_plan_override(payload: dict[str, Any]) -> dict[str, Any]:
    """Record HITL approval for a SaaS plan override (admin-only gate)."""
    tenant_id = _tenant_id(payload)
    target_plan = _masked_field(payload, "target_plan", "free")
    reason = _masked_field(payload, "reason", "")
    logger.info("Executed saas_plan_override (tenant=%s, target_plan=%s)", tenant_id, target_plan)
    return _record_result(
        "saas_plan_override",
        tenant_id,
        {"target_plan": target_plan, "reason": reason},
        f"עקיפת המסלול ל-'{target_plan}' עבור tenant='{tenant_id}' אושרה ידנית.",
    )


def execute_car_insurance_quote_draft(payload: dict[str, Any]) -> dict[str, Any]:
    """Record HITL approval for an insurance counter-quote draft (PII-masked, no auto-send)."""
    tenant_id = _tenant_id(payload)
    insurer = _masked_field(payload, "insurer", "Insurer")
    plate = mask_license_plate(str(payload.get("masked_plate") or payload.get("license_plate") or ""))
    logger.info("Executed car_insurance_quote_draft (tenant=%s, insurer=%s)", tenant_id, insurer)
    return _record_result(
        "car_insurance_quote_draft",
        tenant_id,
        {"insurer": insurer, "masked_plate": plate},
        f"טיוטת הבקשה להצעת ביטוח מול '{insurer}' אושרה לעריכה ידנית (לא נשלחה אוטומטית).",
    )


def execute_meeting_followup_bundle(payload: dict[str, Any]) -> dict[str, Any]:
    """Record HITL approval for a meeting follow-up bundle (never auto-sends)."""
    tenant_id = _tenant_id(payload)
    meeting_id = _masked_field(payload, "meeting_id", "mtg_unknown")
    title = _masked_field(payload, "title", "Meeting")
    logger.info("Executed meeting_followup_bundle (tenant=%s, meeting_id=%s)", tenant_id, meeting_id)
    return _record_result(
        "meeting_followup_bundle",
        tenant_id,
        {"meeting_id": meeting_id, "title": title},
        f"חבילת ההמשך לפגישה '{title}' ({meeting_id}) אושרה לעריכה/שליחה ידנית.",
    )


PHASE35_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "subscription_cancel_draft": execute_subscription_cancel_draft,
    "saas_plan_override": execute_saas_plan_override,
    "car_insurance_quote_draft": execute_car_insurance_quote_draft,
    "meeting_followup_bundle": execute_meeting_followup_bundle,
}

__all__ = [
    "EXECUTED_PHASE35_ACTIONS",
    "PHASE35_HANDLERS",
    "build_phase35_dry_run_preview",
    "execute_car_insurance_quote_draft",
    "execute_meeting_followup_bundle",
    "execute_saas_plan_override",
    "execute_subscription_cancel_draft",
    "mask_phase35_pii",
]

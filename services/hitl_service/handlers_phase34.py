"""Phase 34A & 34B HITL v2 action handlers & dry-run previews (no auto-send)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from shared.schemas_phase34_contract import LEGAL_DISCLAIMER_HE

logger = logging.getLogger(__name__)
EXECUTED_PHASE34_ACTIONS: list[dict[str, Any]] = []


def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"


def build_phase34_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build a safe dry-run preview for Phase 34 HITL approval cards."""
    tenant_id = _tenant_id(payload)
    if action_type == "contract_counter_draft":
        title = str(payload.get("contract_title") or "Untitled Contract").strip()
        return {
            "kind": "phase34_contract_counter_draft",
            "action_type": action_type,
            "tenant_id": tenant_id,
            "contract_title": title,
            "auto_send": False,
            "disclaimer": LEGAL_DISCLAIMER_HE,
            "summary_line": f"[Contract Redline] אישור טיוטת תגובה עבור '{title}' (tenant='{tenant_id}', HIGH HITL — ללא שליחה אוטומטית)",
        }
    company = str(payload.get("company") or "Company").strip()
    role = str(payload.get("role") or "Role").strip()
    return {
        "kind": "phase34_career_outreach_draft",
        "action_type": action_type,
        "tenant_id": tenant_id,
        "company": company,
        "role": role,
        "auto_send": False,
        "summary_line": f"[Career Coach] אישור טיוטת פנייה עבור {company} — {role} (tenant='{tenant_id}', MEDIUM HITL — ללא שליחה אוטומטית)",
    }


def execute_contract_counter_draft(payload: dict[str, Any]) -> dict[str, Any]:
    """Record HITL approval for a contract counter-draft (never sends email or signs)."""
    tenant_id = _tenant_id(payload)
    title = str(payload.get("contract_title") or "Untitled Contract").strip()
    approved_at = datetime.now(UTC).isoformat()
    logger.info("Executed contract_counter_draft approval (tenant=%s, title=%s)", tenant_id, title)
    res: dict[str, Any] = {
        "status": "executed",
        "action_type": "contract_counter_draft",
        "tenant_id": tenant_id,
        "contract_title": title,
        "hitl_approved": True,
        "sent": False,
        "approved_at": approved_at,
        "disclaimer": LEGAL_DISCLAIMER_HE,
        "summary": f"טיוטת התגובה עבור '{title}' אושרה לשמירה/עריכה ידנית (לא נשלחה אוטומטית).",
    }
    EXECUTED_PHASE34_ACTIONS.append(res)
    return res


def execute_career_outreach_draft(payload: dict[str, Any]) -> dict[str, Any]:
    """Record HITL approval for a recruiter outreach draft (never auto-sends)."""
    tenant_id = _tenant_id(payload)
    company = str(payload.get("company") or "Company").strip()
    role = str(payload.get("role") or "Role").strip()
    approved_at = datetime.now(UTC).isoformat()
    logger.info("Executed career_outreach_draft approval (tenant=%s, company=%s, role=%s)", tenant_id, company, role)
    res: dict[str, Any] = {
        "status": "executed",
        "action_type": "career_outreach_draft",
        "tenant_id": tenant_id,
        "company": company,
        "role": role,
        "hitl_approved": True,
        "sent": False,
        "approved_at": approved_at,
        "summary": f"טיוטת הפנייה עבור {company} — {role} אושרה לעריכה/שליחה ידנית (לא נשלחה אוטומטית).",
    }
    EXECUTED_PHASE34_ACTIONS.append(res)
    return res


PHASE34_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "contract_counter_draft": execute_contract_counter_draft,
    "career_outreach_draft": execute_career_outreach_draft,
}

"""Phase 36 HITL v2 CRITICAL handler, preview, and ledger signing for pc_autopilot_execute_plan."""
from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.hitl_service.config import get_hitl_settings
from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.gui_guard import redact_screen_pii, validate_gui_window
from services.local_pc_bridge.security_guard import compute_bridge_hmac
from shared.rbac import Role, parse_role
from shared.schemas_phase36_autopilot import AUTOPILOT_APPROVAL_ACTION, AutopilotRunRequest

logger = logging.getLogger(__name__)
EXECUTED_PHASE36_ACTIONS: list[dict[str, Any]] = []
_PHASE36_LEDGER_SIGNER = AuditLedgerSigner()

def get_phase36_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign pc_autopilot_execute_plan receipts."""
    return _PHASE36_LEDGER_SIGNER

def _allowed_windows() -> tuple[str, ...]:
    raw = os.getenv("PC_ALLOWED_GUI_WINDOWS")
    return (PCBridgeSettings(pc_allowed_gui_windows=raw) if raw is not None else PCBridgeSettings()).parsed_allowed_gui_windows()

def _sanitize_steps(raw_steps: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    sanitized, masked_all = [], []
    for idx, step in enumerate(raw_steps, start=1):
        item = {**step, "step_index": step.get("step_index", idx)}
        if item.get("text"):
            item["text"], entities = redact_screen_pii(str(item["text"]))
            masked_all.extend(entities)
        sanitized.append(item)
    return sanitized, sorted(set(masked_all))

def _check_window(title: str, allowed_list: tuple[str, ...], label: str = "window") -> None:
    if title:
        ok, reason = validate_gui_window(title, allowed_list)
        if not ok:
            raise HTTPException(status_code=403, detail=f"Autopilot {label} denied: {reason}")


def _call_live_autopilot_bridge(req: AutopilotRunRequest) -> dict[str, Any] | None:
    cfg = get_hitl_settings()
    live_flag = os.getenv("PC_AUTOPILOT_LIVE_ENABLED", "false").strip().lower() == "true"
    if not cfg.pc_bridge_enabled or not cfg.pc_bridge_secret or not live_flag or req.dry_run:
        return None
    raw, ts = json.dumps(req.model_dump(mode="json")).encode("utf-8"), str(int(time.time()))
    headers = {
        "Content-Type": "application/json", "X-PC-Bridge-Timestamp": ts,
        "X-PC-Bridge-Signature": compute_bridge_hmac(cfg.pc_bridge_secret, ts, raw),
    }
    try:
        with httpx.Client(timeout=cfg.pc_bridge_timeout_seconds) as client:
            resp = client.post(f"{cfg.pc_bridge_url.rstrip('/')}/pc/autopilot/run-plan", content=raw, headers=headers)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("Local PC Bridge Autopilot returned %s", exc.response.status_code)
        raise HTTPException(status_code=exc.response.status_code, detail="PC Bridge Autopilot failed.") from exc
    except Exception as exc:
        logger.warning("Local PC Bridge Autopilot unreachable: %s", exc)
        raise HTTPException(status_code=502, detail="Local PC Bridge unreachable.") from exc


def build_phase36_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory PII-redacted dry-run preview for pc_autopilot_execute_plan."""
    plan_id = str(payload.get("plan_id") or "ap_unknown").strip()
    win = str(payload.get("window_title") or payload.get("target_window") or "").strip()
    sanitized, masked = _sanitize_steps(payload.get("steps") if isinstance(payload.get("steps"), list) else [])
    ok, reason = validate_gui_window(win, _allowed_windows()) if win else (False, "missing_window_title")
    summary = f"[PC Autopilot CRITICAL] plan={plan_id} window='{win}' steps={len(sanitized)} (ttl=600s, allow_auto_approve=False)"
    return {
        "kind": "phase36_pc_autopilot", "action_type": action_type, "plan_id": plan_id,
        "window_title": win, "steps_count": len(sanitized), "steps_preview": sanitized,
        "masked_entities": masked, "guard_allowed": ok, "guard_reason": reason,
        "allow_auto_approve": False, "ttl_seconds": 600, "ledger_sign_required": True, "summary_line": summary,
    }


def execute_pc_autopilot_execute_plan(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only autopilot plan approval with AuditLedgerSigner receipt."""
    raw_role = payload.get("role") or payload.get("user_role") or payload.get("requested_by_role")
    if parse_role(raw_role, default=Role.VIEWER) is not Role.ADMIN:
        raise HTTPException(status_code=403, detail="pc_autopilot_execute_plan requires 'admin' role.")
    preview = str(payload.get("dry_run_preview") or "").strip()
    if not preview:
        raise HTTPException(status_code=400, detail="pc_autopilot_execute_plan requires dry_run_preview.")
    allowed_list, win = _allowed_windows(), str(payload.get("window_title") or payload.get("target_window") or "").strip()
    _check_window(win, allowed_list)
    sanitized, masked = _sanitize_steps(payload.get("steps") if isinstance(payload.get("steps"), list) else [])
    for step in sanitized:
        _check_window(str(step.get("target_window") or "").strip(), allowed_list, "step window")
    dry_run = bool(payload.get("dry_run", True))
    tenant_id = str(payload.get("tenant_id") or "default").strip() or "default"
    plan_id, ref_id = str(payload.get("plan_id") or f"ap_{uuid4().hex[:10]}").strip(), f"p36_{uuid4().hex[:10]}"
    receipt = _PHASE36_LEDGER_SIGNER.append_receipt(tenant_id, ref_id, {
        "action_id": ref_id, "action_type": AUTOPILOT_APPROVAL_ACTION, "risk_level": "CRITICAL",
        "plan_id": plan_id, "window_title": win, "steps_count": len(sanitized),
        "dry_run_preview": preview, "dry_run": dry_run, "masked_entities": masked,
    })
    try:
        req = AutopilotRunRequest(
            plan_id=plan_id, tenant_id=tenant_id, steps=sanitized, target_window=win or None, dry_run=dry_run,
            ledger_signature=receipt.jws_signature,
            hitl_approval_id=str(payload["hitl_approval_id"]) if payload.get("hitl_approval_id") else None,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid autopilot plan: {exc.errors()[:2]}") from exc
    live = _call_live_autopilot_bridge(req)
    entry: dict[str, Any] = {
        "mode": "live" if live is not None else "dry_run", "action_type": AUTOPILOT_APPROVAL_ACTION,
        "execution_ref": ref_id, "plan_id": plan_id, "tenant_id": tenant_id, "target": win,
        "steps_count": len(req.steps), "dry_run": dry_run, "risk_level": "CRITICAL",
        "allow_auto_approve": False, "ttl_seconds": 600, "masked_entities": masked, "executed": live is not None,
        "ledger_sign_required": True, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"), "executed_at": datetime.now(UTC).isoformat(),
        **({"bridge_result": live} if live is not None else {}),
    }
    EXECUTED_PHASE36_ACTIONS.append(entry)
    return entry


PHASE36_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {AUTOPILOT_APPROVAL_ACTION: execute_pc_autopilot_execute_plan}
__all__ = ["EXECUTED_PHASE36_ACTIONS", "PHASE36_HANDLERS", "build_phase36_dry_run_preview", "execute_pc_autopilot_execute_plan", "get_phase36_ledger_signer"]

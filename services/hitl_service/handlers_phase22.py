"""Phase 22 HITL v2 CRITICAL action handler, dry-run preview, and ledger signing for pc_gui_action."""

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
from services.local_pc_bridge.gui_guard import (
    build_gui_dry_run_preview,
    redact_screen_pii,
    validate_gui_window,
)
from services.local_pc_bridge.security_guard import compute_bridge_hmac
from shared.rbac import Role, parse_role
from shared.schemas_phase22 import PCGuiActionRequest

logger = logging.getLogger(__name__)

EXECUTED_PHASE22_ACTIONS: list[dict[str, Any]] = []
_PHASE22_LEDGER_SIGNER = AuditLedgerSigner()


def get_phase22_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to hash-chain and JWS-sign pc_gui_action receipts."""
    return _PHASE22_LEDGER_SIGNER


def _allowed_windows() -> tuple[str, ...]:
    raw = os.getenv("PC_ALLOWED_GUI_WINDOWS")
    return PCBridgeSettings(pc_allowed_gui_windows=raw).parsed_allowed_gui_windows() if raw is not None else PCBridgeSettings().parsed_allowed_gui_windows()


def _call_live_gui_bridge(req: PCGuiActionRequest) -> dict[str, Any] | None:
    cfg = get_hitl_settings()
    if not cfg.pc_bridge_enabled or not cfg.pc_bridge_secret:
        return None
    raw = json.dumps(req.model_dump(mode="json")).encode("utf-8")
    ts = str(int(time.time()))
    headers = {"Content-Type": "application/json", "X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": compute_bridge_hmac(cfg.pc_bridge_secret, ts, raw)}
    url = f"{cfg.pc_bridge_url.rstrip('/')}/pc/gui/action"
    try:
        with httpx.Client(timeout=cfg.pc_bridge_timeout_seconds) as client:
            resp = client.post(url, content=raw, headers=headers)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("Local PC Bridge GUI returned %s: %s", exc.response.status_code, exc.response.text[:300])
        raise HTTPException(status_code=exc.response.status_code, detail="Local PC Bridge GUI request failed.") from exc
    except Exception as exc:
        logger.warning("Local PC Bridge GUI unreachable: %s", exc)
        raise HTTPException(status_code=502, detail="Local PC Bridge unreachable.") from exc


def build_phase22_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory dry-run preview with hard deny-list check and masked text."""
    gui_action = str(payload.get("action_type") or "focus_window").strip()
    window_title = str(payload.get("window_title") or "").strip()
    masked_text, masked_entities = redact_screen_pii(str(payload.get("text") or ""))
    guard_allowed, guard_reason = validate_gui_window(window_title, _allowed_windows()) if window_title else (False, "missing_window_title")
    try:
        req = PCGuiActionRequest(
            action_type=gui_action, window_title=window_title or "unknown",
            x=payload.get("x"), y=payload.get("y"), text=masked_text or None,
            button=str(payload.get("button") or "left"), dry_run=True,
        )
        summary = build_gui_dry_run_preview(req, masked_text=masked_text)
    except ValidationError:
        summary = f"[PC GUI CRITICAL] action={gui_action} window='{window_title}' (invalid_payload)"
    return {
        "kind": "phase22_pc_gui", "action_type": action_type, "gui_action_type": gui_action,
        "window_title": window_title, "x": payload.get("x"), "y": payload.get("y"),
        "button": str(payload.get("button") or "left"), "masked_text": masked_text,
        "masked_entities": masked_entities, "guard_allowed": guard_allowed,
        "guard_reason": guard_reason, "ledger_sign_required": True, "summary_line": summary,
    }


def execute_pc_gui_action(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only GUI action with mandatory preview, guard check, and ledger receipt."""
    raw_role = payload.get("role") or payload.get("user_role") or payload.get("requested_by_role")
    if parse_role(raw_role, default=Role.VIEWER) is not Role.ADMIN:
        raise HTTPException(status_code=403, detail="pc_gui_action is restricted to 'admin' role only.")
    dry_run_preview = str(payload.get("dry_run_preview") or "").strip()
    if not dry_run_preview:
        raise HTTPException(status_code=400, detail="pc_gui_action requires an explicit dry_run_preview.")
    window_title = str(payload.get("window_title") or "").strip()
    allowed, reason = validate_gui_window(window_title, _allowed_windows())
    if not allowed:
        raise HTTPException(status_code=403, detail=f"GUI window denied: {reason}")
    masked_text, masked_entities = redact_screen_pii(str(payload.get("text") or ""))
    dry_run_flag = bool(payload.get("dry_run", True))
    tenant_id = str(payload.get("tenant_id") or "default").strip() or "default"
    ref_id = f"p22_{uuid4().hex[:10]}"
    receipt = _PHASE22_LEDGER_SIGNER.append_receipt(tenant_id, ref_id, {
        "action_id": ref_id, "action_type": "pc_gui_action", "risk_level": "CRITICAL",
        "gui_action_type": str(payload.get("action_type") or ""), "window_title": window_title,
        "dry_run_preview": dry_run_preview, "dry_run": dry_run_flag, "masked_entities": masked_entities,
    })
    try:
        req = PCGuiActionRequest(
            action_type=str(payload.get("action_type") or ""), window_title=window_title,
            x=payload.get("x"), y=payload.get("y"), text=masked_text or None,
            button=str(payload.get("button") or "left"), dry_run=dry_run_flag,
            hitl_approval_id=str(payload["hitl_approval_id"]) if payload.get("hitl_approval_id") else None,
            ledger_signature=receipt.jws_signature,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid pc_gui_action payload: {exc.errors()[:2]}") from exc

    live = _call_live_gui_bridge(req)
    entry: dict[str, Any] = {
        "mode": "live" if live is not None else "dry_run", "action_type": "pc_gui_action",
        "execution_ref": ref_id, "target": window_title, "gui_action_type": req.action_type,
        "window_title": window_title, "dry_run_preview": dry_run_preview, "dry_run": dry_run_flag,
        "risk_level": "CRITICAL", "masked_entities": masked_entities, "executed": live is not None,
        "ledger_sign_required": True, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"), "executed_at": datetime.now(UTC).isoformat(),
        "rollback_payload": {"reversible": False, "execution_ref": ref_id, "window_title": window_title, "note": "Signed in tamper-evident ledger"},
    }
    if live is not None:
        entry["bridge_result"] = live
    EXECUTED_PHASE22_ACTIONS.append(entry)
    return entry


PHASE22_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "pc_gui_action": execute_pc_gui_action,
}

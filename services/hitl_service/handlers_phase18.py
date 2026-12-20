"""Phase 18 HITL v2 action handlers & dry-run previews for Local PC Ops Bridge."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException

from services.hitl_service.config import get_hitl_settings
from services.local_pc_bridge.config import DEFAULT_ALLOWED_APPS, DEFAULT_ALLOWED_PS_ALIASES
from services.local_pc_bridge.security_guard import (
    _check_hard_deny,
    compute_bridge_hmac,
    validate_powershell_alias,
    validate_safe_arg,
)

logger = logging.getLogger(__name__)

EXECUTED_PHASE18_ACTIONS: list[dict[str, Any]] = []


def _call_live_pc_bridge(method: str, path: str, body_dict: dict[str, Any]) -> dict[str, Any] | None:
    """Invoke the loopback Local PC Ops Bridge via HMAC when PC_BRIDGE_ENABLED=true."""
    cfg = get_hitl_settings()
    if not cfg.pc_bridge_enabled or not cfg.pc_bridge_secret:
        return None
    raw = json.dumps(body_dict).encode("utf-8")
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-PC-Bridge-Timestamp": ts,
        "X-PC-Bridge-Signature": compute_bridge_hmac(cfg.pc_bridge_secret, ts, raw),
    }
    url = f"{cfg.pc_bridge_url.rstrip('/')}{path}"
    try:
        with httpx.Client(timeout=cfg.pc_bridge_timeout_seconds) as client:
            resp = client.request(method, url, content=raw, headers=headers)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("Local PC Bridge returned %s: %s", exc.response.status_code, exc.response.text[:300])
        raise HTTPException(status_code=exc.response.status_code, detail="Local PC Bridge request failed.") from exc
    except Exception as exc:
        logger.warning("Local PC Bridge unreachable: %s", exc)
        raise HTTPException(status_code=502, detail="Local PC Bridge unreachable.") from exc


def _record_phase18(
    action_type: str,
    target: str,
    details: dict[str, Any],
    *,
    reversible: bool = False,
    ledger_sign_required: bool = False,
    rollback_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ref_id = f"p18_{uuid4().hex[:10]}"
    entry: dict[str, Any] = {
        "mode": "dry_run",
        "action_type": action_type,
        "execution_ref": ref_id,
        "target": target,
        "ledger_sign_required": ledger_sign_required,
        "executed_at": datetime.now(UTC).isoformat(),
        **details,
        "rollback_payload": {
            "reversible": reversible,
            "execution_ref": ref_id,
            **(rollback_meta or {}),
        },
    }
    EXECUTED_PHASE18_ACTIONS.append(entry)
    return entry


def build_phase18_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a structured, transparent dry-run preview before HITL approval."""
    if action_type == "pc_file_organize":
        src = str(payload.get("source_path") or "")
        dst = str(payload.get("dest_path") or "")
        summary = f"[PC Dry-Run] Move '{src}' -> '{dst}' (allowlisted paths only)"
        return {"kind": "phase18_pc", "action_type": action_type, "source_path": src, "dest_path": dst, "summary_line": summary}
    if action_type == "pc_app_launch":
        app_name = str(payload.get("app_name") or "").strip().lower()
        args = [str(a) for a in (payload.get("args") or [])]
        summary = f"[PC Live] Launch app '{app_name}' args={args} (executes on the local PC after HITL approval)"
        return {"kind": "phase18_pc", "action_type": action_type, "app_name": app_name, "args": args, "summary_line": summary}
    alias = str(payload.get("command_alias") or "").strip().lower()
    args = [str(a) for a in (payload.get("args") or [])]
    timeout = min(max(1, int(payload.get("timeout_seconds") or 30)), 30)
    summary = f"[PC CRITICAL Live] Run PowerShell alias '{alias}' (shell=False, timeout={timeout}s; executes on the local PC after HITL approval)"
    return {
        "kind": "phase18_pc",
        "action_type": action_type,
        "command_alias": alias,
        "args": args,
        "timeout_seconds": timeout,
        "ledger_sign_required": True,
        "summary_line": summary,
    }


def execute_pc_file_organize(payload: dict[str, Any]) -> dict[str, Any]:
    src = str(payload.get("source_path") or "").strip()
    dst = str(payload.get("dest_path") or "").strip()
    if not src or not dst:
        raise HTTPException(status_code=400, detail="source_path and dest_path are required.")
    try:
        _check_hard_deny(src)
        _check_hard_deny(dst)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return _record_phase18(
        "pc_file_organize",
        f"{src} -> {dst}",
        {"source_path": src, "dest_path": dst, "organized": False, "executed": False},
        reversible=True,
        rollback_meta={"source_path": dst, "dest_path": src},
    )


def execute_pc_app_launch(payload: dict[str, Any]) -> dict[str, Any]:
    app_name = str(payload.get("app_name") or "").strip().lower()
    args = [str(a) for a in (payload.get("args") or [])]
    if app_name not in DEFAULT_ALLOWED_APPS:
        raise HTTPException(status_code=403, detail=f"App '{app_name}' is not in PC_ALLOWED_APPS.")
    try:
        safe_args = [validate_safe_arg(a) for a in args]
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    live = _call_live_pc_bridge("POST", "/pc/apps/launch", {"app_name": app_name, "args": safe_args, "dry_run": False})
    details: dict[str, Any] = {"app_name": app_name, "args": safe_args, "launched": live is not None, "executed": live is not None}
    if live is not None:
        details["stdout"] = str(live.get("stdout") or "")
        details["bridge_status"] = live.get("status")
    rec = _record_phase18("pc_app_launch", app_name, details, reversible=False)
    if live is not None:
        rec["mode"] = "live"
    return rec


def execute_pc_powershell_run(payload: dict[str, Any]) -> dict[str, Any]:
    alias = str(payload.get("command_alias") or "").strip()
    args = [str(a) for a in (payload.get("args") or [])]
    dry_run_preview = str(payload.get("dry_run_preview") or "").strip()
    if not dry_run_preview:
        raise HTTPException(status_code=400, detail="pc_powershell_run requires an explicit dry_run_preview.")
    try:
        clean_alias = validate_powershell_alias(alias, args, DEFAULT_ALLOWED_PS_ALIASES)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    timeout = min(max(1, int(payload.get("timeout_seconds") or 30)), 30)
    live = _call_live_pc_bridge(
        "POST", "/pc/powershell/run",
        {"command_alias": clean_alias, "args": args, "timeout_seconds": timeout, "dry_run": False},
    )
    details: dict[str, Any] = {
        "command_alias": clean_alias, "args": args, "timeout_seconds": timeout,
        "dry_run_preview": dry_run_preview, "shell": False, "executed": live is not None,
    }
    if live is not None:
        details["stdout"] = str(live.get("stdout") or "")[:3000]
        details["stderr"] = str(live.get("stderr") or "")[:800]
        details["bridge_status"] = live.get("status")
    rec = _record_phase18(
        "pc_powershell_run", clean_alias, details, reversible=False, ledger_sign_required=True,
        rollback_meta={"command_alias": clean_alias, "note": "Governed alias execution logged to cryptographic ledger"},
    )
    if live is not None:
        rec["mode"] = "live"
    return rec


PHASE18_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "pc_file_organize": execute_pc_file_organize,
    "pc_app_launch": execute_pc_app_launch,
    "pc_powershell_run": execute_pc_powershell_run,
}

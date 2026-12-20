"""Phase 18 HITL v2 action handlers & dry-run previews for Local PC Ops Bridge."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.local_pc_bridge.config import DEFAULT_ALLOWED_APPS, DEFAULT_ALLOWED_PS_ALIASES
from services.local_pc_bridge.security_guard import (
    _check_hard_deny,
    validate_powershell_alias,
    validate_safe_arg,
)

EXECUTED_PHASE18_ACTIONS: list[dict[str, Any]] = []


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
        summary = f"[PC Dry-Run] Launch app '{app_name}' args={args}"
        return {"kind": "phase18_pc", "action_type": action_type, "app_name": app_name, "args": args, "summary_line": summary}
    alias = str(payload.get("command_alias") or "").strip().lower()
    args = [str(a) for a in (payload.get("args") or [])]
    timeout = min(max(1, int(payload.get("timeout_seconds") or 30)), 30)
    summary = f"[PC CRITICAL Dry-Run] Run PowerShell alias '{alias}' (shell=False, timeout={timeout}s)"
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
        {"source_path": src, "dest_path": dst, "organized": True},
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
    return _record_phase18(
        "pc_app_launch",
        app_name,
        {"app_name": app_name, "args": safe_args, "launched": True},
        reversible=False,
    )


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
    return _record_phase18(
        "pc_powershell_run",
        clean_alias,
        {
            "command_alias": clean_alias,
            "args": args,
            "timeout_seconds": timeout,
            "dry_run_preview": dry_run_preview,
            "shell": False,
        },
        reversible=False,
        ledger_sign_required=True,
        rollback_meta={"command_alias": clean_alias, "note": "Governed alias execution logged to cryptographic ledger"},
    )


PHASE18_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "pc_file_organize": execute_pc_file_organize,
    "pc_app_launch": execute_pc_app_launch,
    "pc_powershell_run": execute_pc_powershell_run,
}

"""Phase 38 MCP Tool #84: autonomous_browser_use (bounded read-only + CRITICAL HITL write)."""

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.local_pc_bridge.browser_use_executor import (
    BrowserPlanLimitError,
    BrowserUrlDeniedError,
    execute_browser_task,
    get_browser_run,
    validate_browser_url,
)
from services.local_pc_bridge.gui_guard import redact_screen_pii
from shared.schemas_phase38_browser import (
    BROWSER_APPROVAL_ACTION,
    MAX_BROWSER_DOMAINS,
    MAX_BROWSER_STEPS,
    MAX_BROWSER_TIMEOUT_SECONDS,
)

logger = logging.getLogger(__name__)
SUPPORTED_BROWSER_ACTIONS: frozenset[str] = frozenset({"compare", "browse", "status", "propose_submit"})
BROWSER_HITL_RISK_LEVEL, BROWSER_HITL_TTL_SECONDS = "CRITICAL", 600
_BROWSER_LEDGER_SIGNER = AuditLedgerSigner()


def get_browser_ledger_signer() -> AuditLedgerSigner:
    """Return AuditLedgerSigner used to sign browser_use_submit_action proposals."""
    return _BROWSER_LEDGER_SIGNER


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "status_code": status_code,
        "error_code": error_code,
        "supported_actions": sorted(SUPPORTED_BROWSER_ACTIONS),
    }
    if message:
        out["error"] = message
    return out


def _handle_status(run_id: str, tenant_id: str) -> dict[str, Any]:
    clean_id = (run_id or "").strip()
    if not clean_id:
        return _err(400, "MISSING_RUN_ID", "run_id is required for status.")
    try:
        data = get_browser_run(clean_id, tenant_id)
    except PermissionError:
        return _err(403, "FORBIDDEN", "Cross-tenant browser run access denied.")
    if data is None:
        return _err(404, "RUN_NOT_FOUND", f"Browser run '{clean_id}' not found.")
    return {"ok": True, "status_code": 200, **data}


def _handle_propose_submit(
    target_url: str,
    form_summary: str,
    run_id: str,
    tenant_id: str,
    role: str,
) -> dict[str, Any]:
    if role != "admin":
        return _err(403, "FORBIDDEN", "Only 'admin' role may invoke propose_submit.")
    clean_url = (target_url or "").strip()
    if not clean_url:
        return _err(400, "MISSING_TARGET_URL", "target_url is required for propose_submit.")
    try:
        safe_url = validate_browser_url(clean_url, resolve_dns=False)
    except BrowserUrlDeniedError as exc:
        return _err(403, exc.code, str(exc)[:200])
    safe_summary, masked = redact_screen_pii((form_summary or "Web form submission").strip()[:500])
    rid = (run_id or "").strip() or f"br_{uuid4().hex[:12]}"
    ref_id = f"bsub_{uuid4().hex[:10]}"
    preview = f"[Browser CRITICAL] url='{safe_url}' action='{safe_summary}' (ttl=600s, allow_auto_approve=False)"
    receipt = _BROWSER_LEDGER_SIGNER.append_receipt(tenant_id, ref_id, {
        "action_id": ref_id,
        "action_type": BROWSER_APPROVAL_ACTION,
        "risk_level": BROWSER_HITL_RISK_LEVEL,
        "run_id": rid,
        "target_url": safe_url,
        "form_summary": safe_summary,
        "dry_run_preview": preview,
        "masked_entities": masked,
    })
    return {
        "ok": True,
        "status_code": 200,
        "status": "pending_hitl",
        "run_id": rid,
        "tenant_id": tenant_id,
        "target_url": safe_url,
        "form_summary": safe_summary,
        "dry_run_preview": preview,
        "masked_entities": masked,
        "approval_action": BROWSER_APPROVAL_ACTION,
        "risk_level": BROWSER_HITL_RISK_LEVEL,
        "allow_auto_approve": False,
        "ttl_seconds": BROWSER_HITL_TTL_SECONDS,
        "hitl_required": True,
        "executed_write": False,
        "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"),
    }


def autonomous_browser_use(
    action: str = "compare",
    query: str = "",
    goal: str = "",
    target_urls: list[str] | None = None,
    run_id: str = "",
    target_url: str = "",
    form_summary: str = "",
    tenant_id: str = "default",
    caller_role: str = "viewer",
    *,
    steps: list[dict[str, Any]] | None = None,
    timeout_seconds: float = float(MAX_BROWSER_TIMEOUT_SECONDS),
    mock_mode: bool | None = None,
    raw_dom_override: str | None = None,
) -> dict[str, Any]:
    """Run bounded read-only browser comparison/browsing, inspect status, or propose CRITICAL write."""
    act = (action or "").strip().lower()
    tid = (tenant_id or "default").strip() or "default"
    role = (caller_role or "viewer").strip().lower()
    if act not in SUPPORTED_BROWSER_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")
    if act == "status":
        return _handle_status(run_id, tid)
    if act == "propose_submit":
        return _handle_propose_submit(target_url, form_summary, run_id, tid, role)
    urls = list(target_urls or [])
    raw_steps = list(steps or [])
    if len(raw_steps) > MAX_BROWSER_STEPS or len(urls) > MAX_BROWSER_DOMAINS or float(timeout_seconds) > MAX_BROWSER_TIMEOUT_SECONDS:
        return _err(400, "BROWSER_PLAN_LIMIT_EXCEEDED", "Plan exceeds <=8 steps, <=3 domains, or <=30s timeout.")
    if not urls and target_url:
        urls = [target_url]
    payload: dict[str, Any] = {
        "run_id": (run_id or "").strip() or f"br_{uuid4().hex[:12]}",
        "tenant_id": tid,
        "goal": (goal or query or "").strip(),
        "query": (query or goal or "").strip(),
        "action": "compare" if act == "compare" else "navigate",
        "target_urls": urls,
        "steps": raw_steps,
        "timeout_seconds": float(timeout_seconds),
        "dry_run": True,
    }
    try:
        result = execute_browser_task(payload, mock_mode=mock_mode, raw_dom_override=raw_dom_override)
        return {"ok": True, "status_code": 200, **result.model_dump(mode="json")}
    except BrowserPlanLimitError as exc:
        return _err(400, exc.code, str(exc)[:200])
    except BrowserUrlDeniedError as exc:
        return _err(403, exc.code, str(exc)[:200])
    except PermissionError as exc:
        return _err(403, "FORBIDDEN", str(exc)[:200])
    except ValueError as exc:
        code = "BROWSER_PLAN_LIMIT_EXCEEDED" if "BROWSER_PLAN_LIMIT_EXCEEDED" in str(exc) else "INVALID_BROWSER_REQUEST"
        return _err(400, code, str(exc)[:200])
    except Exception as exc:
        logger.warning("autonomous_browser_use failed: %s", type(exc).__name__)
        return _err(502, "BROWSER_EXECUTION_ERROR", "Browser execution failed safely.")


__all__ = [
    "BROWSER_HITL_RISK_LEVEL", "BROWSER_HITL_TTL_SECONDS", "SUPPORTED_BROWSER_ACTIONS",
    "autonomous_browser_use", "get_browser_ledger_signer",
]

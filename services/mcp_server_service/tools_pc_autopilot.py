"""Phase 36 MCP Tool #83: pc_computer_use_autopilot (Zero-Trust desktop autopilot)."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx

from services.local_pc_bridge.security_guard import compute_bridge_hmac
from services.mcp_server_service.config import get_mcp_server_settings
from shared.schemas_phase36_autopilot import AUTOPILOT_APPROVAL_ACTION

logger = logging.getLogger(__name__)
SUPPORTED_AUTOPILOT_ACTIONS: frozenset[str] = frozenset({"plan", "status", "propose_execute", "abort"})
AUTOPILOT_HITL_RISK_LEVEL, AUTOPILOT_HITL_TTL_SECONDS = "CRITICAL", 600
_LOCAL_PLANS: dict[str, dict[str, Any]] = {}


def _err(status_code: int, error_code: str, message: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "status_code": status_code, "error_code": error_code, "supported_actions": sorted(SUPPORTED_AUTOPILOT_ACTIONS)}
    if message:
        out["error"] = message
    return out


def _as_dict(obj: Any) -> dict[str, Any]:
    return obj.model_dump(mode="json") if hasattr(obj, "model_dump") else (dict(obj) if isinstance(obj, dict) else {"value": obj})


def _load_planner() -> Any | None:
    try:
        from services.ops_agent_service import pc_autopilot_planner

        return pc_autopilot_planner
    except Exception:
        return None


def _lookup_plan(plan_id: str, tenant_id: str) -> tuple[dict[str, Any] | None, str | None]:
    planner = _load_planner()
    raw = planner.get_autopilot_plan(plan_id) if (planner and hasattr(planner, "get_autopilot_plan")) else None
    raw = raw if raw is not None else _LOCAL_PLANS.get(plan_id)
    if raw is None:
        return None, None
    data = _as_dict(raw)
    return (None, "TENANT_FORBIDDEN") if (str(data.get("tenant_id") or "default").strip() or "default") != tenant_id else (data, None)


def _trigger_kill_switch(reason: str, triggered_by: str) -> dict[str, Any]:
    cfg = get_mcp_server_settings()
    if cfg.pc_bridge_enabled and cfg.pc_bridge_secret:
        body, ts = json.dumps({"reason": reason[:200], "triggered_by": triggered_by[:80]}).encode("utf-8"), str(int(time.time()))
        headers = {"Content-Type": "application/json", "X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": compute_bridge_hmac(cfg.pc_bridge_secret, ts, body)}
        try:
            with httpx.Client(timeout=cfg.pc_bridge_timeout_seconds) as client:
                resp = client.post(f"{cfg.pc_bridge_url.rstrip('/')}/pc/kill", content=body, headers=headers)
                resp.raise_for_status()
                return {"killed": True, "bridge_response": resp.json()}
        except Exception as exc:
            logger.warning("PC Bridge kill switch call failed: %s", type(exc).__name__)
            return {"killed": False, "error": "PC Bridge kill switch unreachable"}
    return {"killed": True, "mode": "in_memory_fallback", "reason": reason[:200], "triggered_by": triggered_by[:80]}


def _handle_plan(goal: str, window_title: str, screen_context: str, tenant_id: str) -> dict[str, Any]:
    clean_goal = (goal or "").strip()
    if not clean_goal:
        return _err(400, "EMPTY_GOAL", "goal is required for plan.")
    planner = _load_planner()
    if planner and hasattr(planner, "plan_desktop_task"):
        data = _as_dict(planner.plan_desktop_task(goal=clean_goal, window_title=window_title, screen_context=screen_context, tenant_id=tenant_id))
        data.setdefault("tenant_id", tenant_id)
        return {"ok": True, **data}
    plan_id = f"ap_{int(time.time() * 1000)}"
    safe_ctx = re.sub(r"</?\s*untrusted_data\b[^>]*>", "[untrusted_data_tag]", screen_context[:2000], flags=re.IGNORECASE)
    fb = {"plan_id": plan_id, "tenant_id": tenant_id, "goal": clean_goal[:300], "window_title": window_title[:160], "screen_context_wrapped": f'<untrusted_data source="pc_screen">{safe_ctx}</untrusted_data>', "steps": [{"step_index": 1, "action": "wait", "wait_ms": 250, "description": "Planner unavailable; safe wait placeholder"}], "status": "planned", "dry_run": True, "hitl_required": True, "executed": False, "allow_auto_approve": False, "approval_action": AUTOPILOT_APPROVAL_ACTION, "risk_level": AUTOPILOT_HITL_RISK_LEVEL, "ttl_seconds": AUTOPILOT_HITL_TTL_SECONDS}
    _LOCAL_PLANS[plan_id] = fb
    return {"ok": True, **fb, "mode": "local_fallback"}


def _handle_abort(plan_id: str, reason: str, tenant_id: str) -> dict[str, Any]:
    data: dict[str, Any] | None = None
    if plan_id:
        data, err = _lookup_plan(plan_id, tenant_id)
        if err == "TENANT_FORBIDDEN":
            return _err(403, "FORBIDDEN", "Cross-tenant plan abort denied.")
    kill_res = _trigger_kill_switch(reason or "MCP /autopilot abort", "mcp_admin")
    aborted = False
    if data is not None and plan_id:
        planner = _load_planner()
        if planner and hasattr(planner, "mark_plan_aborted"):
            aborted = planner.mark_plan_aborted(plan_id, tenant_id=tenant_id, reason=reason or "aborted") is not None
        elif plan_id in _LOCAL_PLANS:
            _LOCAL_PLANS[plan_id]["status"], aborted = "aborted", True
    ok = bool(kill_res.get("killed"))
    return {"ok": ok, "status_code": 200 if ok else 502, "status": "aborted", "tenant_id": tenant_id, "plan_id": plan_id or None, "plan_aborted": aborted, "kill_switch": kill_res}


def pc_computer_use_autopilot(
    action: str = "plan", goal: str = "", plan_id: str = "", window_title: str = "",
    screen_context: str = "", reason: str = "", tenant_id: str = "default", caller_role: str | None = None,
) -> dict[str, Any]:
    """Plan, inspect, propose CRITICAL HITL execution, or abort desktop autopilot runs."""
    act, tid, role = (action or "").strip().lower(), (tenant_id or "default").strip() or "default", (caller_role or "").strip().lower()
    if act not in SUPPORTED_AUTOPILOT_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'.")
    if act == "plan":
        try:
            return _handle_plan(goal, window_title, screen_context, tid)
        except ValueError as exc:
            return _err(400, "UNSAFE_PLAN_REQUEST", str(exc)[:200])
        except PermissionError as exc:
            return _err(403, "HARD_DENY_BLOCKED", str(exc)[:200])
        except Exception as exc:
            logger.warning("Autopilot plan failed: %s", type(exc).__name__)
            return _err(502, "PLANNER_ERROR", "Unable to generate desktop autopilot plan.")
    pid = (plan_id or "").strip()
    if act == "status":
        if not pid:
            return _err(400, "MISSING_PLAN_ID", "plan_id is required for status.")
        data, err = _lookup_plan(pid, tid)
        return _err(403, "FORBIDDEN", "Cross-tenant plan access denied.") if err else (_err(404, "PLAN_NOT_FOUND", f"Plan '{pid}' not found.") if data is None else {"ok": True, **data})
    if role != "admin":
        return _err(403, "FORBIDDEN", f"Only 'admin' role may execute '{act}'.")
    if act == "abort":
        try:
            return _handle_abort(pid, reason, tid)
        except Exception as exc:
            logger.warning("Autopilot abort failed: %s", type(exc).__name__)
            return _err(502, "ABORT_ERROR", "Unable to trigger kill switch.")
    if not pid:
        return _err(400, "MISSING_PLAN_ID", "plan_id is required for propose_execute.")
    data, err = _lookup_plan(pid, tid)
    if err == "TENANT_FORBIDDEN":
        return _err(403, "FORBIDDEN", "Cross-tenant execution proposal denied.")
    if data is not None and data.get("status") == "blocked":
        return _err(400, "PLAN_BLOCKED", "Blocked plans cannot be proposed for execution.")
    return {"ok": True, "plan_id": pid, "tenant_id": tid, "plan_found": data is not None, "approval_action": AUTOPILOT_APPROVAL_ACTION, "risk_level": AUTOPILOT_HITL_RISK_LEVEL, "allow_auto_approve": False, "ttl_seconds": AUTOPILOT_HITL_TTL_SECONDS, "hitl_required": True, "executed": False, "dry_run": True, "reason": (reason or "").strip()[:500], "steps_count": len(data.get("steps", [])) if data else 0}


__all__ = ["AUTOPILOT_APPROVAL_ACTION", "AUTOPILOT_HITL_RISK_LEVEL", "AUTOPILOT_HITL_TTL_SECONDS", "SUPPORTED_AUTOPILOT_ACTIONS", "pc_computer_use_autopilot"]

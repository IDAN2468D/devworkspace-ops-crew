"""Phase 44/45 MCP Tool #90: oref_alerts_ops (Pikud HaOref alerts, RBAC, HITL v2)."""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import uuid4

from services.mcp_server_service.config import get_mcp_server_settings
from services.mcp_server_service.tools_oref_clients import (
    HttpOrefAlertsClient,
    InMemoryOrefAlertsClient,
    OrefAlertsBackend,
    mask_profile_chat_id,
    sanitize_alert,
)
from services.mcp_server_service.tools_oref_v3 import (
    OREF_V3_READ_ACTIONS,
    run_oref_v3_read_action,
)
from shared.schemas_phase44_oref import (
    FORBIDDEN,
    OREF_INVALID_INPUT,
    OREF_READ_ACTIONS,
    OREF_SUBSCRIBE_ACTION,
    OREF_UNSUBSCRIBE_ACTION,
    OREF_UPSTREAM_UNAVAILABLE,
    OREF_WRITE_ACTIONS,
    SAFETY_DISCLAIMER,
    OrefAlert,
    OrefAlertError,
    OrefToolResult,
    wrap_untrusted_oref,
)

OREF_V2_READ_ACTIONS: frozenset[str] = OREF_READ_ACTIONS | frozenset({"stats", "profiles"}) | OREF_V3_READ_ACTIONS
OREF_ALLOWED_ACTIONS: frozenset[str] = OREF_V2_READ_ACTIONS | OREF_WRITE_ACTIONS
OREF_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
PHASE44_STRICT_TENANT_TOOLS: frozenset[str] = frozenset()
MAX_OREF_HITL_PROPOSALS = 500
OREF_HITL_PROPOSALS: list[dict[str, Any]] = []
_DEFAULT_FALLBACK_CLIENT = InMemoryOrefAlertsClient()


def get_default_oref_client() -> InMemoryOrefAlertsClient: return _DEFAULT_FALLBACK_CLIENT
def reset_oref_tool_state() -> None: OREF_HITL_PROPOSALS.clear()


def _parse_int_bounded(raw: Any, field: str, lo: int, hi: int) -> int:
    if isinstance(raw, (bool, float)):
        raise OrefAlertError(f"{OREF_INVALID_INPUT}: invalid {field} type '{type(raw).__name__}'.", code=OREF_INVALID_INPUT, status_code=400)
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str) and re.fullmatch(r"[+-]?\d+", raw.strip()):
        val = int(raw.strip())
    else:
        raise OrefAlertError(f"{OREF_INVALID_INPUT}: invalid {field} '{raw}'.", code=OREF_INVALID_INPUT, status_code=400)
    return max(lo, min(val, hi))


def _err(status_code: int, code: str, message: str, *, action: str) -> dict[str, Any]:
    return OrefToolResult(ok=False, action=action, status_code=status_code, error_code=code, message=message, executed_write=False, safety_disclaimer=SAFETY_DISCLAIMER).model_dump(mode="json")


def _wrap_alerts(alerts: list[OrefAlert]) -> str:
    rows = [{"id": a.id, "title": a.title, "desc": a.desc, "cities": a.cities, "alert_date": a.alert_date} for a in alerts]
    return wrap_untrusted_oref(json.dumps(rows, ensure_ascii=False))


def _run_read_v2(
    backend: OrefAlertsBackend, act: str, mode_default: str, *,
    days: int, include_drills: bool, tenant_id: str | None, chat_id: str | None,
) -> dict[str, Any]:
    if act == "stats":
        fn = getattr(backend, "get_stats", None)
        if not callable(fn):
            return _err(503, OREF_UPSTREAM_UNAVAILABLE, "Backend does not support stats.", action=act)
        stats = fn(days=days, include_drills=include_drills)
        base = OrefToolResult(ok=True, action=act, mode=str(stats.get("mode") or mode_default), read_only=True, executed_write=False, untrusted_data=wrap_untrusted_oref(json.dumps(stats.get("top_cities") or [], ensure_ascii=False)), safety_disclaimer=SAFETY_DISCLAIMER).model_dump(mode="json")
        return {**base, "stats": stats}
    fn = getattr(backend, "list_profiles", None)
    if not callable(fn):
        return _err(503, OREF_UPSTREAM_UNAVAILABLE, "Backend does not support profiles.", action=act)
    data = fn(tenant_id=tenant_id, chat_id=chat_id)
    profiles = [mask_profile_chat_id(p) for p in ((data.get("profiles") if isinstance(data, dict) else []) or []) if isinstance(p, dict)]
    base = OrefToolResult(ok=True, action=act, mode=str(data.get("mode") or mode_default), read_only=True, executed_write=False, untrusted_data=wrap_untrusted_oref(json.dumps(profiles, ensure_ascii=False)), safety_disclaimer=SAFETY_DISCLAIMER).model_dump(mode="json")
    return {**base, "profiles": profiles}


def _run_with_backend(
    backend: OrefAlertsBackend, act: str, city: str | None, limit: int, role: str, *,
    days: int = 7, include_drills: bool = False, tenant_id: str | None = None, chat_id: str | None = None,
) -> dict[str, Any]:
    clean_city = (city or "").strip() or None
    mode_default = "offline_fallback" if isinstance(backend, InMemoryOrefAlertsClient) else "live"
    if act in ("active", "history"):
        payload = backend.get_active(city=clean_city) if act == "active" else backend.get_history(city=clean_city, limit=limit)
        alerts = [sanitize_alert(x) for x in (payload.get("alerts") or []) if isinstance(x, (dict, OrefAlert))]
        is_active = bool(payload.get("active", bool(alerts))) if act == "active" else False
        return OrefToolResult(ok=True, action=act, mode=str(payload.get("mode") or mode_default), read_only=True, executed_write=False, active=is_active, alerts=alerts, untrusted_data=_wrap_alerts(alerts), safety_disclaimer=SAFETY_DISCLAIMER).model_dump(mode="json")
    if act == "status":
        st = backend.get_status()
        return OrefToolResult(ok=True, action=act, mode=str(st.get("mode") or mode_default), read_only=True, executed_write=False, active=int(st.get("active_count") or 0) > 0, subscriptions=[str(s) for s in (st.get("target_cities") or [])], poller_status=st, safety_disclaimer=SAFETY_DISCLAIMER).model_dump(mode="json")
    if act == "list_subscriptions":
        subs = backend.list_subscriptions()
        return OrefToolResult(ok=True, action=act, mode=mode_default, read_only=True, executed_write=False, subscriptions=subs, untrusted_data=wrap_untrusted_oref(json.dumps(subs, ensure_ascii=False)), safety_disclaimer=SAFETY_DISCLAIMER).model_dump(mode="json")
    if act in OREF_V3_READ_ACTIONS:
        return run_oref_v3_read_action(backend, act, city=clean_city, mode_default=mode_default)
    if act in ("stats", "profiles"):
        return _run_read_v2(backend, act, mode_default, days=days, include_drills=include_drills, tenant_id=tenant_id, chat_id=chat_id)
    if role not in OREF_WRITE_ROLES:
        return _err(403, FORBIDDEN, f"{act} requires operator, developer, or admin role.", action=act)
    if not clean_city:
        return _err(400, OREF_INVALID_INPUT, f"{act} requires a non-empty city.", action=act)
    current = backend.list_subscriptions()
    if act == "propose_subscribe":
        proposed, hitl_action, verb = (["*"] if clean_city == "*" else sorted({c for c in current if c != "*"} | {clean_city})), OREF_SUBSCRIBE_ACTION, "Subscribe to"
    else:
        proposed, hitl_action, verb = ([c for c in current if c != clean_city] or ["*"]), OREF_UNSUBSCRIBE_ACTION, "Unsubscribe from"
    preview = {"proposal_id": f"orefprop_{uuid4().hex[:10]}", "action": act, "city": clean_city, "current_subscriptions": current, "proposed_subscriptions": proposed, "summary": f"{verb} Pikud HaOref alerts for '{clean_city}'"}
    res = OrefToolResult(ok=True, action=act, mode=mode_default, read_only=False, executed_write=False, subscriptions=current, risk_level="MEDIUM", hitl_action_type=hitl_action, dry_run_preview=preview, untrusted_data=wrap_untrusted_oref(clean_city), message="pending_hitl", safety_disclaimer=SAFETY_DISCLAIMER).model_dump(mode="json")
    OREF_HITL_PROPOSALS.append(res)
    if len(OREF_HITL_PROPOSALS) > MAX_OREF_HITL_PROPOSALS:
        del OREF_HITL_PROPOSALS[:-MAX_OREF_HITL_PROPOSALS]
    return res


def oref_alerts_ops(
    action: str = "active", city: str | None = None, limit: int = 20, caller_role: str = "viewer", *,
    days: int = 7, include_drills: bool = False, tenant_id: str | None = None,
    chat_id: str | None = None, client: OrefAlertsBackend | None = None,
) -> dict[str, Any]:
    """MCP Tool #90: Pikud HaOref alerts reader (Phase 44/45) and HITL-gated proposer."""
    act, role = (action or "").strip().lower(), (caller_role or "viewer").strip().lower()
    if act not in OREF_ALLOWED_ACTIONS:
        return _err(400, OREF_INVALID_INPUT, f"Unsupported action '{act}'.", action=act)
    if act not in OREF_V2_READ_ACTIONS and role not in OREF_WRITE_ROLES:
        return _err(403, FORBIDDEN, f"{act} requires operator, developer, or admin role.", action=act)
    try:
        capped, bounded_days = _parse_int_bounded(limit, "limit", 1, 100), _parse_int_bounded(days, "days", 1, 90)
        kw = dict(days=bounded_days, include_drills=bool(include_drills), tenant_id=tenant_id, chat_id=chat_id)
        if client is not None:
            return _run_with_backend(client, act, city, capped, role, **kw)
        settings = get_mcp_server_settings()
        if settings.oref_alerts_enabled and settings.oref_alerts_service_url.strip():
            try:
                return _run_with_backend(HttpOrefAlertsClient(settings.oref_alerts_service_url, settings.oref_alerts_timeout_seconds), act, city, capped, role, **kw)
            except OrefAlertError:
                return _run_with_backend(_DEFAULT_FALLBACK_CLIENT, act, city, capped, role, **kw)
        return _run_with_backend(_DEFAULT_FALLBACK_CLIENT, act, city, capped, role, **kw)
    except OrefAlertError as exc:
        return _err(exc.status_code, exc.code, str(exc), action=act)


__all__ = [
    "HttpOrefAlertsClient", "InMemoryOrefAlertsClient", "MAX_OREF_HITL_PROPOSALS",
    "OREF_ALLOWED_ACTIONS", "OREF_HITL_PROPOSALS", "OREF_V2_READ_ACTIONS", "OREF_WRITE_ROLES",
    "PHASE44_STRICT_TENANT_TOOLS", "get_default_oref_client", "oref_alerts_ops", "reset_oref_tool_state",
]

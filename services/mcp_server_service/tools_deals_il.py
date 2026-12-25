"""MCP Gateway tool #74 (il_deals_hunter) — Phase 32 Read-Only deals & tenant-isolated watchlist."""

from __future__ import annotations

import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

from shared.rbac import check_tool_rbac
from shared.schemas_deals_il import (
    DealsSearchRequest,
    PriceWatchCreateRequest,
    is_allowed_deal_url,
    wrap_untrusted_deal_text,
)

logger = logging.getLogger(__name__)
_READ_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
_WRITE_ROLES = frozenset({"developer", "admin"})
_ALLOWED_ACTIONS = ("search_deals", "add_watch", "list_watches", "remove_watch")


def _err(status_code: int, error_code: str, error: str) -> dict[str, Any]:
    return {"ok": False, "status_code": status_code, "error_code": error_code, "error": error}


def _check_access(caller_role: str, role: str | None, trigger_source: str) -> tuple[str | None, dict[str, Any] | None]:
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(rbac_role, "il_deals_hunter", trigger_source=trigger_source)
    if not allowed or norm_role not in _READ_ROLES:
        return None, _err(403, "FORBIDDEN", reason if not allowed else f"role_forbidden:{norm_role}:il_deals_hunter")
    return norm_role, None


def _sanitize_search_payload(payload: dict[str, Any]) -> dict[str, Any]:
    safe_offers = []
    for offer in payload.get("offers") if isinstance(payload.get("offers"), list) else []:
        if not isinstance(offer, dict) or not is_allowed_deal_url(str(offer.get("url") or "")):
            continue
        item = dict(offer)
        if not item.get("untrusted_snippet"):
            item["untrusted_snippet"] = wrap_untrusted_deal_text(str(item.get("title") or ""))
        safe_offers.append(item)
    raw_links = payload.get("external_check_links")
    safe_links = [
        lnk for lnk in (raw_links if isinstance(raw_links, list) else [])
        if isinstance(lnk, dict) and is_allowed_deal_url(str(lnk.get("url") or ""))
    ]
    return {
        **payload, "ok": True, "offers": safe_offers, "external_check_links": safe_links,
        "read_only": True, "auto_purchase": False,
    }


def _sanitize_watch_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if isinstance(payload.get("watches"), list):
        clean = [
            w for w in payload["watches"]
            if isinstance(w, dict) and (not w.get("last_url") or is_allowed_deal_url(str(w.get("last_url"))))
        ]
        payload = {**payload, "watches": clean}
    elif isinstance(payload.get("watch"), dict) and payload["watch"].get("last_url"):
        if not is_allowed_deal_url(str(payload["watch"]["last_url"])):
            payload = {**payload, "watch": {**payload["watch"], "last_url": None}}
    return {"ok": True, "read_only": True, "auto_purchase": False, **payload}


async def _http_request(method: str, path: str, tenant_id: str, json_body: dict[str, Any] | None = None) -> dict[str, Any] | None:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip().rstrip("/")
    if not (enabled and base_url):
        return None
    timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, f"{base_url}{path}", json=json_body, headers={"X-Tenant-ID": tenant_id})
            if resp.status_code == 404:
                return {"_http_404": True, "detail": resp.text}
            resp.raise_for_status()
            return resp.json()
    except httpx.RequestError as exc:
        logger.warning("israel_lifeops_service unreachable (%s); falling back locally", exc)
        return None


async def il_deals_hunter(
    action: str = "search_deals",
    query: str = "",
    target_ils: float = 0.0,
    watch_id: str = "",
    include_global: bool = True,
    max_results: int = 10,
    chat_id: str = "",
    tenant_id: str = "default",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
) -> dict[str, Any]:
    """Read-Only deals comparison across allowlisted stores and tenant-isolated price watchlist."""
    norm_role, denied = _check_access(caller_role, role, trigger_source)
    if denied is not None or norm_role is None:
        return denied or _err(403, "FORBIDDEN", "Access denied.")
    act = (action or "search_deals").strip().lower()
    if act not in _ALLOWED_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'. Allowed: {', '.join(_ALLOWED_ACTIONS)}.")
    tid = (tenant_id or "default").strip() or "default"
    if act in ("add_watch", "remove_watch") and norm_role not in _WRITE_ROLES:
        return _err(403, "FORBIDDEN", f"role_forbidden:{norm_role}:{act}")

    if act == "search_deals":
        req = DealsSearchRequest(query=query.strip(), include_global=include_global, max_results=max_results, tenant_id=tid)
        data = await _http_request("POST", "/api/v1/il/deals/search", tid, req.model_dump(mode="json"))
        if data is None:
            from services.israel_lifeops_service.deals_il import search_deals

            data = (await search_deals(req)).model_dump(mode="json")
        return _sanitize_search_payload(data)

    if act == "add_watch":
        req = PriceWatchCreateRequest(query=query.strip(), target_ils=target_ils, tenant_id=tid, chat_id=chat_id, include_global=include_global)
        data = await _http_request("POST", "/api/v1/il/deals/watches", tid, req.model_dump(mode="json"))
        if data is None:
            from services.israel_lifeops_service.deals_watchlist import add_watch

            data = {"watch": add_watch(req).model_dump(mode="json")}
        elif "watch" not in data and "watch_id" in data:
            data = {"watch": data}
        return _sanitize_watch_payload(data)

    if act == "list_watches":
        data = await _http_request("GET", f"/api/v1/il/deals/watches?tenant_id={quote(tid, safe='')}", tid)
        if data is None:
            from services.israel_lifeops_service.deals_watchlist import list_watches

            data = {"tenant_id": tid, "watches": [r.model_dump(mode="json") for r in list_watches(tenant_id=tid)]}
        return _sanitize_watch_payload(data)

    wid = watch_id.strip()
    if not wid:
        return _err(400, "MISSING_WATCH_ID", "watch_id is required for remove_watch.")
    data = await _http_request("DELETE", f"/api/v1/il/deals/watches/{quote(wid, safe='')}?tenant_id={quote(tid, safe='')}", tid)
    if data is None:
        from services.israel_lifeops_service.deals_watchlist import remove_watch

        if remove_watch(wid, tenant_id=tid):
            return {"ok": True, "removed": True, "watch_id": wid, "tenant_id": tid, "read_only": True, "auto_purchase": False}
        return _err(404, "WATCH_NOT_FOUND", f"Watch '{wid}' not found for tenant '{tid}'.")
    if data.get("_http_404"):
        return _err(404, "WATCH_NOT_FOUND", f"Watch '{wid}' not found for tenant '{tid}'.")
    return _sanitize_watch_payload(data)

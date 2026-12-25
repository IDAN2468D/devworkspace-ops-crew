"""MCP Gateway tool #75 (il_deals_intelligence) — Phase 33 Read-Only Deals Intelligence."""

from __future__ import annotations

import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

from shared.rbac import check_tool_rbac
from shared.schemas_deals_il import is_allowed_deal_url
from shared.schemas_deals_v2 import DealsCompareRequest, ImportCostRequest, is_safe_store_url

logger = logging.getLogger(__name__)
_READ_ROLES = frozenset({"viewer", "operator", "developer", "admin"})
_ALLOWED_ACTIONS = ("price_history", "compare_products", "import_calculator", "hot_deals", "link_to_deals")


def _err(status_code: int, error_code: str, error: str) -> dict[str, Any]:
    return {"ok": False, "status_code": status_code, "error_code": error_code, "error": error}


def _check_access(caller_role: str, role: str | None, trigger_source: str) -> tuple[str | None, dict[str, Any] | None]:
    norm_role = (role if role is not None else caller_role or "viewer").strip().lower()
    rbac_role = "developer" if norm_role == "operator" else norm_role
    allowed, reason = check_tool_rbac(rbac_role, "il_deals_intelligence", trigger_source=trigger_source)
    if not allowed or norm_role not in _READ_ROLES:
        return None, _err(403, "FORBIDDEN", reason if not allowed else f"role_forbidden:{norm_role}:il_deals_intelligence")
    return norm_role, None


def _sanitize_v2_payload(act: str, payload: dict[str, Any]) -> dict[str, Any]:
    data = dict(payload)
    if act == "price_history" and isinstance(data.get("points"), list):
        data["points"] = [p for p in data["points"] if isinstance(p, dict) and is_allowed_deal_url(str(p.get("url") or ""))]
    elif act == "compare_products":
        for side_key in ("side_a", "side_b"):
            side = data.get(side_key)
            if isinstance(side, dict) and side.get("best_url") and not is_allowed_deal_url(str(side["best_url"])):
                data[side_key] = {**side, "best_url": None}
    elif act == "hot_deals" and isinstance(data.get("deals"), list):
        data["deals"] = [d for d in data["deals"] if isinstance(d, dict) and is_allowed_deal_url(str(d.get("url") or ""))]
    elif act == "link_to_deals" and data.get("ok") is False:
        return {**data, "read_only": True, "auto_purchase": False}
    elif act == "link_to_deals" and not is_safe_store_url(str(data.get("url") or "")):
        return _err(400, "INVALID_STORE_URL", "Disallowed or unsafe store URL.")
    return {**data, "ok": True, "read_only": True, "auto_purchase": False}


async def _http_request(method: str, path: str, tenant_id: str, json_body: dict[str, Any] | None = None) -> dict[str, Any] | None:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip().rstrip("/")
    if not (enabled and base_url):
        return None
    timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, f"{base_url}{path}", json=json_body, headers={"X-Tenant-ID": tenant_id})
            if resp.status_code == 400:
                body = resp.json() if "application/json" in resp.headers.get("content-type", "") else {}
                return body if isinstance(body, dict) else _err(400, "BAD_REQUEST", resp.text)
            resp.raise_for_status()
            return resp.json()
    except httpx.RequestError as exc:
        logger.warning("israel_lifeops_service unreachable (%s); falling back locally", exc)
        return None


async def il_deals_intelligence(
    action: str = "price_history",
    query: str = "",
    product_a: str = "",
    product_b: str = "",
    price_usd: float = 0.0,
    shipping_usd: float = 0.0,
    fx_rate: float | None = None,
    local_best_ils: float | None = None,
    category: str = "",
    limit: int = 5,
    days: int = 30,
    include_chart: bool = False,
    include_global: bool = True,
    url: str = "",
    tenant_id: str = "default",
    caller_role: str = "viewer",
    role: str | None = None,
    trigger_source: str = "user",
) -> dict[str, Any]:
    """Read-Only Deals Intelligence v2: history, compare, 18% VAT import calc, hot deals, link-to-deals."""
    norm_role, denied = _check_access(caller_role, role, trigger_source)
    if denied is not None or norm_role is None:
        return denied or _err(403, "FORBIDDEN", "Access denied.")
    act = (action or "price_history").strip().lower()
    if act not in _ALLOWED_ACTIONS:
        return _err(400, "INVALID_ACTION", f"Unsupported action '{act}'. Allowed: {', '.join(_ALLOWED_ACTIONS)}.")
    tid = (tenant_id or "default").strip() or "default"

    if act == "link_to_deals":
        target_url = (url or "").strip()
        if not is_safe_store_url(target_url):
            return _err(400, "INVALID_STORE_URL", "URL must use HTTPS on an allowlisted store domain (no IPs/private hosts).")
        data = await _http_request("POST", "/api/v1/il/deals/from-url", tid, {"url": target_url, "tenant_id": tid})
        if data is None:
            from services.israel_lifeops_service.deals_intelligence import extract_product_from_url

            data = (await extract_product_from_url(target_url)).model_dump(mode="json")
        return _sanitize_v2_payload(act, data)

    if act == "price_history":
        q_clean = query.strip()
        qs = f"query={quote(q_clean, safe='')}&days={int(days)}&include_chart={str(bool(include_chart)).lower()}&tenant_id={quote(tid, safe='')}"
        data = await _http_request("GET", f"/api/v1/il/deals/history?{qs}", tid)
        if data is None:
            from services.israel_lifeops_service.deals_history import get_price_history

            data = get_price_history(q_clean, tenant_id=tid, days=int(days), include_chart=bool(include_chart)).model_dump(mode="json")
        return _sanitize_v2_payload(act, data)

    if act == "compare_products":
        req = DealsCompareRequest(product_a=product_a.strip(), product_b=product_b.strip(), tenant_id=tid, include_global=include_global)
        data = await _http_request("POST", "/api/v1/il/deals/compare", tid, req.model_dump(mode="json"))
        if data is None:
            from services.israel_lifeops_service.deals_intelligence import compare_products

            data = (await compare_products(req)).model_dump(mode="json")
        return _sanitize_v2_payload(act, data)

    if act == "import_calculator":
        req_imp = ImportCostRequest(query=query.strip(), price_usd=price_usd, shipping_usd=shipping_usd, fx_rate=fx_rate, local_best_ils=local_best_ils, tenant_id=tid)
        data = await _http_request("POST", "/api/v1/il/deals/import", tid, req_imp.model_dump(mode="json"))
        if data is None:
            from services.israel_lifeops_service.deals_intelligence import (
                calculate_import_cost_async,
            )

            data = (await calculate_import_cost_async(req_imp)).model_dump(mode="json")
        return _sanitize_v2_payload(act, data)

    lim = max(1, min(int(limit), 20))
    cat = category.strip()
    data = await _http_request("GET", f"/api/v1/il/deals/hot?category={quote(cat, safe='')}&limit={lim}", tid)
    if data is None:
        from services.israel_lifeops_service.deals_intelligence import fetch_hot_deals

        items = await fetch_hot_deals(category=cat, limit=lim)
        data = {"category": cat, "count": len(items), "deals": [i.model_dump(mode="json") for i in items]}
    elif isinstance(data, list):
        data = {"category": cat, "count": len(data), "deals": data}
    return _sanitize_v2_payload(act, data)

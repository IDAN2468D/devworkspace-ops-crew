"""Phase 32: Specialist Agent #37 — IsraelDealsHunterAgent (Read-Only, zero auto-purchase)."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx
from agno.agent import Agent
from agno.models.google import Gemini

from services.ops_agent_service.guardrails import (
    UNTRUSTED_DATA_SYSTEM_RULE,
    AgentGuardrails,
    wrap_untrusted_data,
)
from shared.schemas_deals_il import (
    ALLOWED_DEAL_DOMAINS,
    DealsSearchRequest,
    PriceWatchCreateRequest,
    is_allowed_deal_url,
    wrap_untrusted_deal_text,
)

DEALS_IL_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "דילים", "דיל", "מבצעים", "מבצע", "השוואת מחירים", "איפה הכי זול", "הכי זול",
    "מחיר יעד", "ירידת מחיר", "מעקב מחיר", "ksp", "ivory", "bug", "lastprice",
    "zap", "amazon", "aliexpress", "deals", "deal", "price drop", "price compare",
    "watchlist", "cheapest",
)

_DEFAULT_GUARD = AgentGuardrails()


def wrap_deals_output(content: Any, source: str = "il_deals") -> str:
    """Scan external deals payloads for indirect injection/PII and wrap in <untrusted_data>."""
    raw = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
    decision = _DEFAULT_GUARD.check_untrusted_data(raw, source=source)
    if not decision.allowed:
        return wrap_untrusted_data(f"[BLOCKED_DEALS_OUTPUT:{decision.reason}]", source=source)
    return decision.sanitized_text


def _sanitize_offers(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep only https allowlisted URLs and force read_only/auto_purchase safety flags."""
    raw_offers = payload.get("offers")
    if isinstance(raw_offers, list):
        safe = [o for o in raw_offers if isinstance(o, dict) and is_allowed_deal_url(str(o.get("url") or ""))]
        payload = {**payload, "offers": safe}
    payload["read_only"] = True
    payload["auto_purchase"] = False
    return payload


async def _call_deals(
    method: str, path: str, payload: dict[str, Any] | None, tenant_id: str, fallback: dict[str, Any],
) -> str:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip()
    if enabled and base_url:
        timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
        headers = {"X-Tenant-ID": (tenant_id or "default").strip()}
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                url = f"{base_url.rstrip('/')}{path}"
                resp = await (client.post(url, json=payload, headers=headers) if method == "POST" else client.get(url, headers=headers))
                resp.raise_for_status()
                return wrap_deals_output(_sanitize_offers(resp.json()))
        except Exception as exc:
            return wrap_deals_output(_sanitize_offers({**fallback, "warning": f"live_unavailable:{exc}"}))
    return wrap_deals_output(_sanitize_offers(fallback))


async def il_deals_search(query: str, include_global: bool = True, max_results: int = 10, tenant_id: str = "default") -> str:
    """Read-Only: compare product prices across allowlisted Israeli & global stores normalized to ILS."""
    req = DealsSearchRequest(query=query, include_global=include_global, max_results=max_results, tenant_id=tenant_id)
    fb = {
        "query": req.query, "currency": "ILS", "read_only": True, "auto_purchase": False,
        "offline_fallback": True, "potential_savings_ils": 0.0,
        "offers": [{"store": "KSP", "domain": "ksp.co.il", "title": req.query, "url": "https://ksp.co.il/", "price_original": 0.0, "currency": "ILS", "total_ils": 0.0, "untrusted_snippet": wrap_untrusted_deal_text(req.query)}],
    }
    return await _call_deals("POST", "/api/v1/il/deals/search", req.model_dump(mode="json"), req.tenant_id, fb)


async def il_deals_add_watch(query: str, target_ils: float, tenant_id: str = "default", chat_id: str = "", include_global: bool = True) -> str:
    """Create a tenant-isolated price-drop alert watch (no auto-purchase)."""
    req = PriceWatchCreateRequest(query=query, target_ils=target_ils, tenant_id=tenant_id, chat_id=chat_id, include_global=include_global)
    fb = {"ok": True, "offline_fallback": True, "read_only": True, "auto_purchase": False, **req.model_dump(mode="json")}
    return await _call_deals("POST", "/api/v1/il/deals/watches", req.model_dump(mode="json"), req.tenant_id, fb)


async def il_deals_list_watches(tenant_id: str = "default") -> str:
    """Read-Only: list active price-drop watches for the current tenant."""
    tid = (tenant_id or "default").strip()
    fb = {"offline_fallback": True, "read_only": True, "auto_purchase": False, "tenant_id": tid, "watches": []}
    return await _call_deals("GET", f"/api/v1/il/deals/watches?tenant_id={quote(tid, safe='')}", None, tid, fb)


def build_israel_deals_hunter_agent(model: Gemini) -> Agent:
    """Build specialist agent #37: IsraelDealsHunterAgent (Read-Only, zero auto-purchase)."""
    stores = ", ".join(ALLOWED_DEAL_DOMAINS)
    return Agent(
        name="IsraelDealsHunterAgent",
        role="Israeli & global retail deals hunter comparing ILS prices across allowlisted stores",
        model=model,
        tools=[il_deals_search, il_deals_add_watch, il_deals_list_watches],
        instructions=[
            f"Compare prices across allowlisted stores only: {stores}.",
            "STRICTLY Read-Only: NEVER claim an item was purchased or ordered (auto_purchase=False).",
            "Always show prices normalized to ILS (₪), highlight VAT notes for foreign items above $75, and return direct https allowlisted links.",
            UNTRUSTED_DATA_SYSTEM_RULE,
            "Reply concisely in Hebrew while keeping store names, prices in ₪, and URLs clear.",
        ],
        markdown=True,
    )


def build_deals_il_domain_agents(domain: str, make_model: Callable[[], Gemini]) -> list[Agent]:
    """Return IsraelDealsHunterAgent when domain_router selects 'israel_lifeops'."""
    return [build_israel_deals_hunter_agent(make_model())] if domain == "israel_lifeops" else []


__all__ = [
    "DEALS_IL_DOMAIN_KEYWORDS", "build_deals_il_domain_agents", "build_israel_deals_hunter_agent",
    "il_deals_add_watch", "il_deals_list_watches", "il_deals_search", "wrap_deals_output",
]

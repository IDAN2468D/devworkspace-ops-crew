"""Phase 9 Finance Read-Only MCP connectors (Tiingo & Coupler.io) with Redis cache and fallback."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from contextlib import AsyncExitStack
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.guardrails import wrap_untrusted_data

logger = logging.getLogger(__name__)

# Strict Read-Only allowlists (agents CANNOT execute trades or mutate financial datasets via MCP)
TIINGO_READ_TOOLS = ["get_stock_price", "get_fx_rate", "get_crypto_price", "get_financial_news"]
COUPLER_READ_TOOLS = ["list_datasets", "query_financial_report", "get_expense_summary"]
FINANCE_ALLOWLISTS: dict[str, list[str]] = {"tiingo": TIINGO_READ_TOOLS, "coupler": COUPLER_READ_TOOLS}
MARKET_CACHE_TTL_SECONDS = 300

_DEFAULT_QUOTES: dict[str, dict[str, Any]] = {
    "USDILS": {"asset_type": "fx", "price": 3.68, "change_pct_24h": 0.42, "currency": "ILS"},
    "EURILS": {"asset_type": "fx", "price": 3.98, "change_pct_24h": 0.25, "currency": "ILS"},
    "NVDA": {"asset_type": "stock", "price": 142.50, "change_pct_24h": 3.45, "currency": "USD"},
    "MSFT": {"asset_type": "stock", "price": 432.10, "change_pct_24h": 1.15, "currency": "USD"},
    "BTCUSD": {"asset_type": "crypto", "price": 98500.0, "change_pct_24h": 4.20, "currency": "USD"},
    "AAPL": {"asset_type": "stock", "price": 228.40, "change_pct_24h": 0.80, "currency": "USD"},
}
_DEFAULT_CASHFLOW: dict[str, Any] = {
    "period": "2026-12",
    "total_spend_ils": 14850.0,
    "baseline_ils": 12400.0,
    "flagged_subscriptions": ["CloudHost Pro (duplicate charge 199 ILS)", "SaaS Suite X (+28% MoM)"],
    "expenses": [
        {"vendor": "CloudHost Pro", "category": "cloud", "amount_ils": 398.0, "source": "stripe"},
        {"vendor": "SaaS Suite X", "category": "software", "amount_ils": 1450.0, "source": "coupler"},
        {"vendor": "Office & Ops", "category": "operations", "amount_ils": 13002.0, "source": "coupler"},
    ],
}


def is_finance_tool_allowed(server: str, tool_name: str) -> bool:
    return tool_name in FINANCE_ALLOWLISTS.get(server.strip().lower(), [])


def enforce_finance_tool_allowlist(server: str, tool_name: str) -> None:
    if not is_finance_tool_allowed(server, tool_name):
        raise PermissionError(f"Tool '{tool_name}' is not in the Read-Only allowlist for '{server}'")


def market_cache_key(symbol: str) -> str:
    return f"market:tiingo:{symbol.strip().upper()}"


class MarketQuoteCache:
    """Redis-backed 300s TTL market quote cache with deterministic In-Memory fallback."""

    def __init__(self, redis_client: Any = None, ttl_seconds: int = MARKET_CACHE_TTL_SECONDS) -> None:
        self._redis = redis_client
        self.ttl_seconds = ttl_seconds
        self._memory: dict[str, tuple[float, dict[str, Any]]] = {}

    def get(self, symbol: str) -> dict[str, Any] | None:
        key = market_cache_key(symbol)
        if self._redis is not None:
            try:
                raw = self._redis.get(key)
                if raw:
                    return json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
            except Exception as exc:
                logger.warning("Redis market cache get failed (%s); falling back to memory", exc)
        entry = self._memory.get(key)
        if entry is None or time.monotonic() >= entry[0]:
            self._memory.pop(key, None)
            return None
        return deepcopy(entry[1])

    def set(self, symbol: str, payload: dict[str, Any], ttl_seconds: int | None = None) -> None:
        key = market_cache_key(symbol)
        ttl = self.ttl_seconds if ttl_seconds is None else max(1, int(ttl_seconds))
        if self._redis is not None:
            try:
                self._redis.setex(key, ttl, json.dumps(payload, ensure_ascii=False))
            except Exception as exc:
                logger.warning("Redis market cache set failed (%s); storing in memory", exc)
        self._memory[key] = (time.monotonic() + ttl, deepcopy(payload))

    def clear(self) -> None:
        self._memory.clear()


_DEFAULT_CACHE = MarketQuoteCache()


def get_market_cache() -> MarketQuoteCache:
    return _DEFAULT_CACHE


@dataclass
class FinanceMCPBundle:
    """Holds the 2 Phase 9 Finance Read-Only MCP clients (Tiingo & Coupler.io)."""

    tiingo: Any = None
    coupler: Any = None

    async def connect(self, stack: AsyncExitStack, settings: OpsAgentSettings) -> None:
        if not settings.use_real_mcp:
            return
        from agno.tools.mcp import MCPTools

        tiingo_key = getattr(settings, "tiingo_api_key", "") or os.getenv("TIINGO_API_KEY", "")
        tiingo_cmd = getattr(settings, "mcp_tiingo_cmd", "") or os.getenv("MCP_TIINGO_CMD", "") or (
            f"{sys.executable} -m services.ops_agent_service.tiingo_mcp_server" if tiingo_key else ""
        )
        coupler_url = getattr(settings, "mcp_coupler_url", "") or os.getenv("MCP_COUPLER_URL", "")
        coupler_token = getattr(settings, "coupler_api_token", "") or os.getenv("COUPLER_API_TOKEN", "")
        env = {**os.environ, **({"TIINGO_API_KEY": tiingo_key} if tiingo_key else {}), **({"COUPLER_API_TOKEN": coupler_token} if coupler_token else {})}
        if tiingo_cmd:
            try:
                self.tiingo = await stack.enter_async_context(
                    MCPTools(command=tiingo_cmd, env=env, include_tools=TIINGO_READ_TOOLS, timeout_seconds=30)
                )
            except Exception as exc:
                logger.warning("Tiingo MCP unavailable (%s); using offline fallback", exc)
        if coupler_url:
            try:
                self.coupler = await stack.enter_async_context(MCPTools(url=coupler_url, transport="streamable-http", include_tools=COUPLER_READ_TOOLS))
            except Exception as exc:
                logger.warning("Coupler.io MCP unavailable (%s); using offline fallback", exc)

    def active_servers(self) -> list[str]:
        return [name for name in FINANCE_ALLOWLISTS if getattr(self, name) is not None]


def fetch_tiingo_quote(symbol: str, *, asset_type: str | None = None, cache: MarketQuoteCache | None = None, tool_name: str = "get_stock_price") -> dict[str, Any]:
    """Fetch a Read-Only Tiingo quote with 300s cache and deterministic In-Memory fallback."""
    enforce_finance_tool_allowlist("tiingo", tool_name)
    norm_sym = symbol.strip().upper().replace("/", "")
    if not norm_sym:
        raise ValueError("symbol cannot be empty")
    store = cache or _DEFAULT_CACHE
    cached = store.get(norm_sym)
    if cached is not None:
        return {**cached, "cache_hit": True}
    base = _DEFAULT_QUOTES.get(norm_sym, {"asset_type": asset_type or "stock", "price": 100.0, "change_pct_24h": 0.0, "currency": "USD"})
    quote = {
        "symbol": norm_sym, "asset_type": asset_type or base["asset_type"], "price": float(base["price"]),
        "change_pct_24h": float(base["change_pct_24h"]), "currency": str(base["currency"]),
        "source": "in_memory_fallback", "as_of": datetime.now(UTC).isoformat(),
    }
    store.set(norm_sym, quote)
    return {**quote, "cache_hit": False}


def fetch_tiingo_news(symbol: str = "USDILS", *, limit: int = 3) -> str:
    """Fetch financial news and wrap untrusted external content in <untrusted_data> tags."""
    enforce_finance_tool_allowlist("tiingo", "get_financial_news")
    norm_sym = symbol.strip().upper().replace("/", "") or "USDILS"
    items = [
        {"symbol": norm_sym, "headline": f"{norm_sym} steady amid regional macro updates", "source": "tiingo_wire"},
        {"symbol": norm_sym, "headline": f"Analysts monitor {norm_sym} volatility levels", "source": "market_feed"},
    ][: max(1, int(limit))]
    return wrap_untrusted_data(json.dumps({"mode": "in_memory_fallback", "symbol": norm_sym, "articles": items}, ensure_ascii=False), source="tiingo_news")


def list_coupler_datasets() -> dict[str, Any]:
    """List available Read-Only Coupler.io financial datasets (In-Memory fallback)."""
    enforce_finance_tool_allowlist("coupler", "list_datasets")
    return {"mode": "in_memory_fallback", "datasets": ["stripe_charges", "monthly_expenses_ils", "saas_subscriptions"]}


def fetch_coupler_financial_report(period: str = "2026-12", category: str = "all", *, tool_name: str = "query_financial_report") -> dict[str, Any]:
    """Query unified Coupler.io financial/expense report (Read-Only allowlist + fallback)."""
    enforce_finance_tool_allowlist("coupler", tool_name)
    report = deepcopy(_DEFAULT_CASHFLOW)
    report.update({"period": period or report["period"], "category": category or "all", "mode": "in_memory_fallback"})
    return report

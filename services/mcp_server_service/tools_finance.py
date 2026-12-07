"""Phase 9 Finance MCP Gateway tools (Tiingo market/FX & Coupler cashflow variance)."""

from __future__ import annotations

import os
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from services.ops_agent_service.mcp_connectors_finance import (
    fetch_coupler_financial_report,
    fetch_tiingo_news,
    fetch_tiingo_quote,
    get_market_cache,
)
from shared.schemas_phase9 import CashflowVarianceReport, MarketQuote

_DEFAULT_WATCHLIST = ["USDILS", "NVDA", "MSFT", "BTCUSD"]
_mock_overrides: dict[str, Any] = {"quotes": {}, "cashflow": None}


def set_mock_finance_data(*, quotes: dict[str, dict[str, Any]] | None = None, cashflow: dict[str, Any] | None = None) -> None:
    """Override in-memory finance data for deterministic offline tests."""
    if quotes is not None:
        _mock_overrides["quotes"] = {k.strip().upper(): deepcopy(v) for k, v in quotes.items()}
    if cashflow is not None:
        _mock_overrides["cashflow"] = deepcopy(cashflow)


def reset_mock_finance_store() -> None:
    """Reset finance mock overrides and clear in-memory market cache."""
    _mock_overrides["quotes"] = {}
    _mock_overrides["cashflow"] = None
    get_market_cache().clear()


def _infer_asset_and_tool(symbol: str) -> tuple[str, str]:
    sym = symbol.strip().upper().replace("/", "")
    if sym.endswith("ILS") or sym in {"EURUSD", "GBPUSD"}:
        return "fx", "get_fx_rate"
    if sym.startswith(("BTC", "ETH", "SOL")):
        return "crypto", "get_crypto_price"
    return "stock", "get_stock_price"


def _resolve_quote(symbol: str, threshold_pct: float) -> tuple[MarketQuote, bool]:
    sym = symbol.strip().upper().replace("/", "")
    asset_type, tool_name = _infer_asset_and_tool(sym)
    override = _mock_overrides["quotes"].get(sym)
    if override is not None:
        raw = {
            "symbol": sym, "asset_type": override.get("asset_type", asset_type),
            "price": float(override["price"]), "change_pct_24h": float(override.get("change_pct_24h", 0.0)),
            "currency": str(override.get("currency", "ILS" if asset_type == "fx" else "USD")),
            "source": "in_memory_fallback", "as_of": datetime.now(UTC).isoformat(), "cache_hit": False,
        }
    else:
        raw = fetch_tiingo_quote(sym, asset_type=asset_type, tool_name=tool_name)
    quote = MarketQuote(
        symbol=raw["symbol"], asset_type=raw["asset_type"], price=float(raw["price"]),
        change_pct_24h=float(raw["change_pct_24h"]), currency=str(raw["currency"]),
        source=raw.get("source", "in_memory_fallback"), as_of=raw["as_of"],
        threshold_pct=float(threshold_pct), threshold_breached=abs(float(raw["change_pct_24h"])) >= abs(float(threshold_pct)),
    )
    return quote, bool(raw.get("cache_hit", False))


async def get_market_snapshot(
    symbols: list[str] | None = None,
    include_news: bool = False,
    threshold_pct: float = 3.0,
    use_mock: bool = True,
) -> dict[str, Any]:
    """Fetch Read-Only market snapshot across watchlist symbols with threshold alerts."""
    raw_env = os.getenv("MARKET_WATCHLIST", "")
    watchlist = symbols or ([s.strip() for s in raw_env.split(",") if s.strip()] or list(_DEFAULT_WATCHLIST))
    quotes, alerts = [], []
    for sym in watchlist:
        quote, cache_hit = _resolve_quote(sym, threshold_pct)
        quotes.append({**quote.model_dump(mode="json"), "cache_hit": cache_hit})
        if quote.threshold_breached:
            alerts.append({"symbol": quote.symbol, "change_pct_24h": quote.change_pct_24h, "threshold_pct": threshold_pct})
    result: dict[str, Any] = {
        "status": "success", "mode": "in_memory_fallback" if use_mock else "fallback_active",
        "as_of": datetime.now(UTC).isoformat(), "count": len(quotes),
        "threshold_pct": float(threshold_pct), "quotes": quotes, "alerts": alerts,
    }
    if include_news and watchlist:
        result["news_untrusted"] = fetch_tiingo_news(watchlist[0])
    return result


async def get_fx_rate_ils(base_currency: str = "USD", amount: float = 1.0, use_mock: bool = True) -> dict[str, Any]:
    """Fetch FX rate to ILS (e.g., USD/ILS, EUR/ILS) and compute converted ILS amount."""
    base = (base_currency or "").strip().upper()
    if not base:
        raise ValueError("base_currency cannot be empty")
    if float(amount) <= 0:
        raise ValueError("amount must be positive")
    pair = base if base.endswith("ILS") else f"{base}ILS"
    quote, cache_hit = _resolve_quote(pair, threshold_pct=3.0)
    return {
        "status": "success", "mode": "in_memory_fallback" if use_mock else "fallback_active",
        "pair": pair, "base_currency": pair[:-3] or base, "target_currency": "ILS",
        "rate": quote.price, "amount": float(amount), "converted_ils": round(float(amount) * quote.price, 4),
        "change_pct_24h": quote.change_pct_24h, "cache_hit": cache_hit,
        "as_of": quote.as_of.isoformat(), "quote": quote.model_dump(mode="json"),
    }


async def analyze_cashflow_variance(
    period: str = "2026-12",
    category: str = "all",
    variance_threshold_pct: float = 15.0,
    use_mock: bool = True,
) -> dict[str, Any]:
    """Analyze monthly cashflow variance and flagged duplicate subscriptions via Coupler.io."""
    raw = deepcopy(_mock_overrides["cashflow"]) if _mock_overrides["cashflow"] else fetch_coupler_financial_report(period=period, category=category)
    total, baseline = float(raw.get("total_spend_ils", 0.0)), float(raw.get("baseline_ils", 0.0))
    variance_pct = round(((total - baseline) / baseline) * 100.0, 2) if baseline > 0 else 0.0
    flagged = list(raw.get("flagged_subscriptions", []))
    anomaly = variance_pct > float(variance_threshold_pct) or bool(flagged)
    breakdown: dict[str, float] = {}
    for item in raw.get("expenses", []):
        cat = str(item.get("category", "other"))
        breakdown[cat] = round(breakdown.get(cat, 0.0) + float(item.get("amount_ils", 0.0)), 2)
    action = "Propose finance_budget_adjustment via HITL and review flagged subscriptions" if anomaly else "No budget adjustment required"
    report = CashflowVarianceReport(
        period=str(raw.get("period", period)), total_spend_ils=total, baseline_ils=baseline,
        variance_pct=variance_pct, flagged_subscriptions=flagged, recommended_action=action,
        category_breakdown=breakdown, source="in_memory_fallback",
    )
    return {
        "status": "success", "mode": "in_memory_fallback" if use_mock else "fallback_active",
        "anomaly_detected": anomaly, "variance_threshold_pct": float(variance_threshold_pct),
        **report.model_dump(mode="json"),
    }

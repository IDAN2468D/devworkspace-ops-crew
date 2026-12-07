"""Phase 9.1 tests: Finance Read-Only MCP connectors (Tiingo & Coupler.io), cache, and 3 MCP Gateway tools."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest

from services.mcp_server_service.tools_finance import (
    analyze_cashflow_variance,
    get_fx_rate_ils,
    get_market_snapshot,
    reset_mock_finance_store,
    set_mock_finance_data,
)
from services.mcp_server_service.tools_registry import (
    TOOL_REGISTRY,
    check_tool_role_permission,
    list_tool_definitions,
)
from services.ops_agent_service.config import OpsAgentSettings
from services.ops_agent_service.mcp_connectors import FinanceMCPBundle, MCPToolBundle
from services.ops_agent_service.mcp_connectors_finance import (
    COUPLER_READ_TOOLS,
    FINANCE_ALLOWLISTS,
    MARKET_CACHE_TTL_SECONDS,
    TIINGO_READ_TOOLS,
    MarketQuoteCache,
    enforce_finance_tool_allowlist,
    fetch_coupler_financial_report,
    fetch_tiingo_news,
    fetch_tiingo_quote,
    is_finance_tool_allowed,
    list_coupler_datasets,
    market_cache_key,
)


class _FakeRedis:
    """Minimal synchronous Redis double verifying key format and 300s TTL."""

    def __init__(self, *, fail_get: bool = False, fail_set: bool = False) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.fail_get, self.fail_set = fail_get, fail_set

    def get(self, key: str) -> str | None:
        if self.fail_get:
            raise ConnectionError("redis unreachable")
        return self.store.get(key)

    def setex(self, key: str, ttl: int, value: str) -> None:
        if self.fail_set:
            raise ConnectionError("redis write error")
        self.store[key] = value
        self.ttls[key] = ttl


@pytest.fixture(autouse=True)
def _clean_finance_state() -> None:
    reset_mock_finance_store()
    yield
    reset_mock_finance_store()


def test_readonly_allowlists_and_rejection_of_write_tools() -> None:
    assert TIINGO_READ_TOOLS == ["get_stock_price", "get_fx_rate", "get_crypto_price", "get_financial_news"]
    assert COUPLER_READ_TOOLS == ["list_datasets", "query_financial_report", "get_expense_summary"]
    assert set(FINANCE_ALLOWLISTS.keys()) == {"tiingo", "coupler"}
    for tool in TIINGO_READ_TOOLS:
        assert is_finance_tool_allowed("tiingo", tool) is True
        enforce_finance_tool_allowlist("tiingo", tool)
    for tool in COUPLER_READ_TOOLS:
        assert is_finance_tool_allowed("coupler", tool) is True
        enforce_finance_tool_allowlist("coupler", tool)
    for bad_server, bad_tool in [
        ("tiingo", "place_order"), ("tiingo", "execute_trade"),
        ("coupler", "delete_dataset"), ("coupler", "mutate_financial_report"),
        ("unknown_server", "get_stock_price"),
    ]:
        assert is_finance_tool_allowed(bad_server, bad_tool) is False
        with pytest.raises(PermissionError):
            enforce_finance_tool_allowlist(bad_server, bad_tool)
    with pytest.raises(PermissionError):
        fetch_tiingo_quote("NVDA", tool_name="place_order")
    with pytest.raises(PermissionError):
        fetch_coupler_financial_report(tool_name="delete_dataset")


def test_redis_cache_hit_miss_ttl_and_key_format() -> None:
    fake_redis = _FakeRedis()
    cache = MarketQuoteCache(redis_client=fake_redis)
    assert MARKET_CACHE_TTL_SECONDS == 300
    assert market_cache_key("USDILS") == "market:tiingo:USDILS"

    first = fetch_tiingo_quote("NVDA", cache=cache, tool_name="get_stock_price")
    assert first["cache_hit"] is False and first["source"] == "in_memory_fallback"
    assert "market:tiingo:NVDA" in fake_redis.store and fake_redis.ttls["market:tiingo:NVDA"] == 300

    cache.clear()  # prove second read comes from Redis
    second = fetch_tiingo_quote("NVDA", cache=cache, tool_name="get_stock_price")
    assert second["cache_hit"] is True and second["price"] == first["price"]

    fallback_cache = MarketQuoteCache(redis_client=_FakeRedis(fail_get=True, fail_set=True))
    assert fetch_tiingo_quote("MSFT", cache=fallback_cache)["cache_hit"] is False
    assert fetch_tiingo_quote("MSFT", cache=fallback_cache)["cache_hit"] is True


def test_in_memory_cache_expiry_and_untrusted_news_wrapping() -> None:
    cache = MarketQuoteCache(redis_client=None, ttl_seconds=1)
    cache.set("BTCUSD", {"symbol": "BTCUSD", "price": 98500.0}, ttl_seconds=1)
    assert cache.get("BTCUSD") is not None
    cache._memory[market_cache_key("BTCUSD")] = (time.monotonic() - 1.0, {"symbol": "BTCUSD", "price": 98500.0})
    assert cache.get("BTCUSD") is None

    wrapped_news = fetch_tiingo_news("USDILS", limit=2)
    assert wrapped_news.startswith('<untrusted_data source="tiingo_news">')
    assert wrapped_news.endswith("</untrusted_data>")
    parsed = json.loads(wrapped_news.split("\n", 1)[1].rsplit("\n", 1)[0])
    assert parsed["mode"] == "in_memory_fallback" and len(parsed["articles"]) == 2


@pytest.mark.asyncio
async def test_finance_bundle_wiring_and_offline_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    for env_key in ("MCP_TIINGO_CMD", "TIINGO_API_KEY", "MCP_COUPLER_URL", "COUPLER_API_TOKEN"):
        monkeypatch.delenv(env_key, raising=False)
    bundle = MCPToolBundle()
    assert isinstance(bundle.finance, FinanceMCPBundle)
    assert bundle.finance.active_servers() == []
    await bundle.finance.connect(bundle._stack, OpsAgentSettings(_env_file=None, use_real_mcp=False))
    assert bundle.finance.tiingo is None and bundle.finance.coupler is None

    datasets = list_coupler_datasets()
    assert datasets["mode"] == "in_memory_fallback" and "stripe_charges" in datasets["datasets"]
    report = fetch_coupler_financial_report(period="2026-12", tool_name="get_expense_summary")
    assert report["mode"] == "in_memory_fallback" and report["total_spend_ils"] > 0


@pytest.mark.asyncio
async def test_mcp_gateway_finance_tools_and_rbac_registry() -> None:
    assert len(TOOL_REGISTRY) == 24
    names = {item["name"] for item in list_tool_definitions()}
    for tool_name in ("get_market_snapshot", "get_fx_rate_ils", "analyze_cashflow_variance"):
        assert tool_name in names

    assert check_tool_role_permission("viewer", "get_market_snapshot") is True
    assert check_tool_role_permission("viewer", "get_fx_rate_ils") is True
    assert check_tool_role_permission("viewer", "analyze_cashflow_variance") is True
    assert check_tool_role_permission("developer", "analyze_cashflow_variance") is True
    assert check_tool_role_permission("admin", "analyze_cashflow_variance") is True
    assert check_tool_role_permission("guest", "analyze_cashflow_variance") is False

    snap = await get_market_snapshot(symbols=["USDILS", "NVDA", "BTCUSD"], include_news=True, threshold_pct=3.0)
    assert snap["status"] == "success" and snap["count"] == 3
    assert {"NVDA", "BTCUSD"}.issubset({a["symbol"] for a in snap["alerts"]})
    assert snap["news_untrusted"].startswith('<untrusted_data source="tiingo_news">')

    fx = await get_fx_rate_ils(base_currency="USD", amount=100.0)
    assert fx["status"] == "success" and fx["pair"] == "USDILS" and fx["converted_ils"] == pytest.approx(368.0)
    with pytest.raises(ValueError):
        await get_fx_rate_ils(base_currency="", amount=10.0)
    with pytest.raises(ValueError):
        await get_fx_rate_ils(base_currency="USD", amount=0.0)

    cf = await analyze_cashflow_variance(period="2026-12", variance_threshold_pct=15.0)
    assert cf["status"] == "success" and cf["anomaly_detected"] is True and cf["variance_pct"] > 15.0
    assert len(cf["flagged_subscriptions"]) >= 1

    set_mock_finance_data(cashflow={
        "period": "2026-11", "total_spend_ils": 10500.0, "baseline_ils": 10000.0,
        "flagged_subscriptions": [], "expenses": [{"vendor": "Core", "category": "ops", "amount_ils": 10500.0}],
    })
    healthy: dict[str, Any] = await analyze_cashflow_variance(period="2026-11", variance_threshold_pct=15.0)
    assert healthy["anomaly_detected"] is False and healthy["variance_pct"] == pytest.approx(5.0)

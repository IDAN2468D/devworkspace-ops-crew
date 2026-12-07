"""Read-Only Tiingo MCP stdio server exposing stock, FX, crypto, and news tools."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
from fastmcp import FastMCP

mcp = FastMCP("tiingo-finance")
TIINGO_BASE = "https://api.tiingo.com"


def _headers() -> dict[str, str]:
    token = os.getenv("TIINGO_API_KEY", "").strip()
    if not token:
        raise RuntimeError("TIINGO_API_KEY is not configured")
    return {"Authorization": f"Token {token}", "Content-Type": "application/json"}


def _get_json(url: str, *, headers: dict[str, str] | None = None, timeout: float = 10.0) -> Any:
    with httpx.Client(timeout=timeout) as client:
        resp = client.get(url, headers=headers)
        resp.raise_for_status()
        return resp.json()


@mcp.tool()
def get_stock_price(symbol: str) -> str:
    """Get live IEX and latest daily EOD stock price from Tiingo."""
    sym = symbol.strip().upper()
    iex = _get_json(f"{TIINGO_BASE}/iex/{sym}", headers=_headers())
    row = iex[0] if isinstance(iex, list) and iex else (iex if isinstance(iex, dict) else {})
    price = row.get("tngoLast") or row.get("last") or row.get("mid") or row.get("open")
    prev_close = row.get("prevClose")
    if price is None:
        daily = _get_json(f"{TIINGO_BASE}/tiingo/daily/{sym}/prices", headers=_headers())
        drow = daily[0] if isinstance(daily, list) and daily else {}
        price = drow.get("close")
        prev_close = prev_close or drow.get("open")
    change_pct = round(((float(price) - float(prev_close)) / float(prev_close)) * 100, 2) if price and prev_close else None
    payload = {
        "source": "tiingo_live",
        "symbol": sym,
        "price": price,
        "prev_close": prev_close,
        "change_pct": change_pct,
        "open": row.get("open"),
        "high": row.get("high"),
        "low": row.get("low"),
        "timestamp": row.get("timestamp"),
    }
    return json.dumps(payload, ensure_ascii=False)


@mcp.tool()
def get_fx_rate(pair: str = "USDILS") -> str:
    """Get live FX rate from Tiingo FX (with free open.er-api.com fallback for pairs unavailable on Tiingo Free Tier)."""
    norm = pair.strip().upper().replace("/", "")
    data = _get_json(f"{TIINGO_BASE}/tiingo/fx/top?tickers={norm.lower()}", headers=_headers())
    if isinstance(data, list) and data:
        row = data[0]
        return json.dumps(
            {
                "source": "tiingo_fx_live",
                "pair": norm,
                "mid_price": row.get("midPrice"),
                "bid_price": row.get("bidPrice"),
                "ask_price": row.get("askPrice"),
                "timestamp": row.get("quoteTimestamp"),
            },
            ensure_ascii=False,
        )
    if len(norm) == 6:
        base, quote = norm[:3], norm[3:]
        er = _get_json(f"https://open.er-api.com/v6/latest/{base}")
        rate = (er.get("rates") or {}).get(quote)
        if rate is not None:
            return json.dumps(
                {
                    "source": "open_er_api_live",
                    "pair": norm,
                    "rate": rate,
                    "updated_utc": er.get("time_last_update_utc"),
                },
                ensure_ascii=False,
            )
    return json.dumps({"source": "tiingo_fx_live", "pair": norm, "error": "Pair not available"}, ensure_ascii=False)


@mcp.tool()
def get_crypto_price(symbol: str = "BTCUSD") -> str:
    """Get live crypto top-of-book quote from Tiingo Crypto."""
    norm = symbol.strip().lower().replace("/", "")
    data = _get_json(f"{TIINGO_BASE}/tiingo/crypto/top?tickers={norm}", headers=_headers())
    row = data[0] if isinstance(data, list) and data else {}
    top = (row.get("topOfBookData") or [{}])[0]
    payload = {
        "source": "tiingo_crypto_live",
        "symbol": norm.upper(),
        "last_price": top.get("lastPrice"),
        "bid_price": top.get("bidPrice"),
        "ask_price": top.get("askPrice"),
        "timestamp": top.get("quoteTimestamp"),
    }
    return json.dumps(payload, ensure_ascii=False)


@mcp.tool()
def get_financial_news(symbol: str = "NVDA", limit: int = 3) -> str:
    """Get financial news from Tiingo News (returns a clean Free Tier notice if 403)."""
    sym = symbol.strip().lower()
    try:
        items = _get_json(f"{TIINGO_BASE}/tiingo/news?tickers={sym}&limit={max(1, min(limit, 10))}", headers=_headers())
        articles = [
            {"title": a.get("title"), "url": a.get("url"), "source": a.get("source"), "published": a.get("publishedDate")}
            for a in (items if isinstance(items, list) else [])[:limit]
        ]
        return json.dumps({"source": "tiingo_news_live", "symbol": sym.upper(), "articles": articles}, ensure_ascii=False)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 403:
            return json.dumps(
                {
                    "source": "tiingo_free_tier_limit",
                    "symbol": sym.upper(),
                    "message": "Tiingo News API requires a paid Tiingo add-on; live stock/crypto/FX prices remain active.",
                },
                ensure_ascii=False,
            )
        raise


if __name__ == "__main__":
    mcp.run()

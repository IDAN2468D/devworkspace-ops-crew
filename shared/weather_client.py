"""Tomorrow.io Streamable-HTTP MCP client with 15m Redis cache (<=80 LOC)."""

from __future__ import annotations

import inspect
import json
import os
from typing import Any

import httpx

DEFAULT_WEATHER_CITY, DEFAULT_WEATHER_LAT, DEFAULT_WEATHER_LNG = "Rishon LeZion", 31.9730, 34.7925
WEATHER_CACHE_TTL_SECONDS, _TIMEOUT_SECONDS = 900, 5.0
_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def read_weather_env() -> tuple[str, float, float, str]:
    """Read Tomorrow.io MCP URL and default coordinates from environment."""
    url = os.getenv("MCP_WEATHER_URL", "").strip()
    city = os.getenv("DEFAULT_WEATHER_CITY", DEFAULT_WEATHER_CITY).strip() or DEFAULT_WEATHER_CITY
    try:
        return url, float(os.getenv("DEFAULT_WEATHER_LAT", str(DEFAULT_WEATHER_LAT))), float(os.getenv("DEFAULT_WEATHER_LNG", str(DEFAULT_WEATHER_LNG))), city
    except ValueError:
        return url, DEFAULT_WEATHER_LAT, DEFAULT_WEATHER_LNG, city


def _parse_mcp_body(response: httpx.Response) -> dict[str, Any] | None:
    ctype, raw = response.headers.get("content-type", "").lower(), response.text.strip()
    chunks = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")] if ("text/event-stream" in ctype or raw.startswith(("data:", "event:"))) else [raw]
    for chunk in reversed(chunks):
        if chunk and chunk != "[DONE]":
            try:
                if isinstance(item := json.loads(chunk), dict):
                    return item
            except ValueError:
                continue
    return None


async def _redis_op(redis_client: Any, key: str, value: dict[str, Any] | None = None) -> dict[str, Any] | None:
    try:
        if value is None:
            raw = redis_client.get(key)
            raw = await raw if inspect.isawaitable(raw) else raw
            data = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw) if raw else None
            return {**data, "cache_hit": True} if isinstance(data, dict) else None
        res = redis_client.set(key, json.dumps(value, ensure_ascii=False), ex=WEATHER_CACHE_TTL_SECONDS)
        return (await res) and None if inspect.isawaitable(res) else None
    except Exception:
        return None


async def fetch_tomorrow_io_summary(
    lat: float = DEFAULT_WEATHER_LAT, lng: float = DEFAULT_WEATHER_LNG, mcp_url: str = "",
    *, tool_name: str = "tio_mcp_apps_show_summary", client: httpx.AsyncClient | None = None, redis_client: Any | None = None,
) -> dict[str, Any] | None:
    """Call Tomorrow.io MCP over Streamable HTTP (no auth, metric, 5s timeout, 15m Redis cache)."""
    url = (mcp_url or "").strip()
    if not url:
        return None
    cache_key = f"weather:tio:{round(float(lat), 2)}:{round(float(lng), 2)}"
    if redis_client is not None and (cached := await _redis_op(redis_client, cache_key)):
        return cached
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": {"latitude": float(lat), "longitude": float(lng), "units": "metric"}}}
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as owned:
            response = await (client or owned).post(url, json=payload, headers=_HEADERS, timeout=_TIMEOUT_SECONDS)
    except (httpx.HTTPError, OSError):
        return None
    body = _parse_mcp_body(response) if response.status_code < 400 else None
    result = body.get("result") if body and "error" not in body else None
    if not isinstance(result, dict) or result.get("isError"):
        return None
    texts = [str(i.get("text", "")).strip() for i in result.get("content", []) if isinstance(i, dict) and i.get("text")] if isinstance(result.get("content"), list) else []
    summary = " | ".join(texts)[:400] if texts else (json.dumps(result["structuredContent"], ensure_ascii=False)[:400] if isinstance(result.get("structuredContent"), dict) and result["structuredContent"] else "")
    out = {"source": "tomorrow.io", "tool": tool_name, "summary": summary, "raw": result, "cache_hit": False}
    if redis_client is not None:
        await _redis_op(redis_client, cache_key, out)
    return out

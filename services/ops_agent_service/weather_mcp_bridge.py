"""Stateless Streamable-HTTP JSON-RPC bridge for Tomorrow.io MCP Apps (<=80 LOC).

Replaces Agno's default MCPTools entrypoints for Tomorrow.io to avoid:
1. Unnecessary `ping_session()` calls rejected by Tomorrow.io's stateless endpoint.
2. Dropped `structuredContent` (Agno only forwards `content` text to the LLM when non-empty).
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from services.ops_agent_service.output_budget import apply_output_budget

logger = logging.getLogger(__name__)
_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def _parse_rpc_body(response: httpx.Response) -> dict[str, Any] | None:
    ctype, raw = response.headers.get("content-type", "").lower(), response.text.strip()
    if "text/event-stream" in ctype or raw.startswith(("data:", "event:")):
        parsed: dict[str, Any] | None = None
        for line in raw.splitlines():
            chunk = line[5:].strip() if line.startswith("data:") else ""
            if chunk and chunk != "[DONE]":
                try:
                    item = json.loads(chunk)
                    parsed = item if isinstance(item, dict) else parsed
                except ValueError:
                    continue
        return parsed
    try:
        data = response.json()
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _compact_structured(structured: dict[str, Any]) -> dict[str, Any]:
    """Strip verbose HTML `details` blocks while keeping all numeric weather/AQI/pollen data."""
    widget_data = structured.get("widgetData")
    if isinstance(widget_data, list):
        for entry in widget_data:
            days = ((entry or {}).get("data") or {}).get("autoContent", {}).get("days")
            if isinstance(days, list):
                for day in days:
                    if isinstance(day, dict):
                        day.pop("details", None)
    return structured


def _format_result(result: dict[str, Any]) -> str:
    parts: list[str] = []
    content = result.get("content")
    if isinstance(content, list):
        texts = [str(i.get("text", "")).strip() for i in content if isinstance(i, dict) and i.get("text")]
        if texts:
            parts.append("\n".join(texts))
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and structured:
        parts.append(json.dumps(_compact_structured(structured), ensure_ascii=False))
    return apply_output_budget("\n".join(parts) or json.dumps(result, ensure_ascii=False), max_chars=4000)


def patch_tomorrow_io_entrypoints(client: Any, url: str) -> None:
    """Bind stateless JSON-RPC `tools/call` entrypoints onto a Tomorrow.io MCPTools instance."""
    functions = getattr(client, "functions", None)
    if not isinstance(functions, dict) or not url:
        return

    for tool_name, fn in functions.items():
        def _make_entrypoint(name: str):
            async def _call_tool(**kwargs: Any) -> str:
                args = {k: v for k, v in kwargs.items() if not k.startswith("_agno_")}
                payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
                try:
                    async with httpx.AsyncClient(timeout=8.0) as http:
                        resp = await http.post(url, json=payload, headers=_HEADERS)
                except (httpx.HTTPError, OSError) as exc:
                    logger.warning("Tomorrow.io MCP tool '%s' network error: %s", name, exc)
                    return json.dumps({"error": f"Tomorrow.io network error: {exc}"}, ensure_ascii=False)
                body = _parse_rpc_body(resp) if resp.status_code < 400 else None
                result = body.get("result") if isinstance(body, dict) and "error" not in body else None
                if not isinstance(result, dict) or result.get("isError"):
                    err = (body or {}).get("error") if isinstance(body, dict) else f"HTTP {resp.status_code}"
                    logger.warning("Tomorrow.io MCP tool '%s' error: %s", name, err)
                    return json.dumps({"error": str(err)}, ensure_ascii=False)
                return _format_result(result)

            return _call_tool

        fn.entrypoint = _make_entrypoint(tool_name)

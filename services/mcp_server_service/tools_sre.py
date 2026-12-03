"""SRE observability MCP tools (Prometheus, Tempo, Service Graph) with In-Memory/Mock fallback."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

import httpx

from services.mcp_server_service.config import get_mcp_server_settings

settings = get_mcp_server_settings()

_DEFAULT_PROMETHEUS_SERIES: list[dict[str, Any]] = [
    {"metric": {"__name__": "up", "service": "api-gateway", "instance": "api-gateway:8000"}, "value": [1733260800.0, "1"]},
    {"metric": {"__name__": "up", "service": "ops-agent-service", "instance": "ops-agent-service:8004"}, "value": [1733260800.0, "1"]},
    {"metric": {"__name__": "http_requests_error_rate", "service": "ops-agent-service"}, "value": [1733260800.0, "0.02"]},
]
_DEFAULT_TEMPO_TRACES: list[dict[str, Any]] = [
    {"traceID": "4bf92f3577b34da6a3ce929d0e0e4736", "rootServiceName": "api-gateway", "rootTraceName": "POST /api/v1/ops/run", "durationMs": 420, "status": "OK", "spanCount": 6},
    {"traceID": "8a1c4e92b70142f59d3a10c4e5b27f11", "rootServiceName": "ops-agent-service", "rootTraceName": "IncidentSREAgent.investigate", "durationMs": 1350, "status": "ERROR", "spanCount": 9},
]
_DEFAULT_SERVICE_EDGES: list[dict[str, Any]] = [
    {"source": "api-gateway", "target": "ops-agent-service", "rps": 14.2, "error_rate": 0.01, "p95_ms": 210.0},
    {"source": "ops-agent-service", "target": "mcp-server-service", "rps": 8.5, "error_rate": 0.0, "p95_ms": 95.0},
    {"source": "ops-agent-service", "target": "hitl-service", "rps": 3.1, "error_rate": 0.0, "p95_ms": 45.0},
    {"source": "scheduler-service", "target": "ops-agent-service", "rps": 0.5, "error_rate": 0.0, "p95_ms": 180.0},
]
_mock_store: dict[str, Any] = {
    "prometheus": deepcopy(_DEFAULT_PROMETHEUS_SERIES),
    "tempo": deepcopy(_DEFAULT_TEMPO_TRACES),
    "graph_edges": deepcopy(_DEFAULT_SERVICE_EDGES),
}


def set_mock_sre_data(
    *,
    prometheus: list[dict[str, Any]] | None = None,
    tempo: list[dict[str, Any]] | None = None,
    graph_edges: list[dict[str, Any]] | None = None,
) -> None:
    """Override in-memory mock SRE data for deterministic offline tests."""
    if prometheus is not None:
        _mock_store["prometheus"] = deepcopy(prometheus)
    if tempo is not None:
        _mock_store["tempo"] = deepcopy(tempo)
    if graph_edges is not None:
        _mock_store["graph_edges"] = deepcopy(graph_edges)


def reset_mock_sre_store() -> None:
    """Restore default in-memory mock SRE data."""
    _mock_store["prometheus"] = deepcopy(_DEFAULT_PROMETHEUS_SERIES)
    _mock_store["tempo"] = deepcopy(_DEFAULT_TEMPO_TRACES)
    _mock_store["graph_edges"] = deepcopy(_DEFAULT_SERVICE_EDGES)


def _mock_prometheus(promql: str, mode: str, warning: str | None = None) -> dict[str, Any]:
    q_low = promql.lower()
    series = _mock_store["prometheus"]
    matched = [
        s for s in series
        if str(s.get("metric", {}).get("__name__", "")).lower() in q_low
        or str(s.get("metric", {}).get("service", "")).lower() in q_low
    ]
    out: dict[str, Any] = {
        "status": "success",
        "mode": mode,
        "query": promql,
        "evaluated_at": datetime.now(UTC).isoformat(),
        "data": {"resultType": "vector", "result": deepcopy(matched or series)},
    }
    if warning:
        out["warning"] = warning
    return out


async def query_prometheus_instant(promql: str, time: str | None = None, use_mock: bool = False) -> dict[str, Any]:
    """Run an instant PromQL query against Prometheus with safe In-Memory fallback."""
    query = (promql or "").strip()
    if not query:
        raise ValueError("promql cannot be empty")
    if use_mock or not settings.sre_live_enabled:
        return _mock_prometheus(query, mode="mock")

    params = {"query": query, **({"time": time} if time else {})}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.prometheus_url.rstrip('/')}/api/v1/query", params=params)
            resp.raise_for_status()
            body = resp.json()
            return {"status": body.get("status", "success"), "mode": "live", "query": query, "data": body.get("data", {})}
    except Exception as exc:
        return _mock_prometheus(query, mode="mock_fallback", warning=str(exc))


def _mock_tempo(svc: str, limit: int, min_ms: int, mode: str, warning: str | None = None) -> dict[str, Any]:
    svc_low = svc.lower()
    traces = [
        t for t in _mock_store["tempo"]
        if (svc_low in {"*", "all"} or str(t.get("rootServiceName", "")).lower() == svc_low)
        and int(t.get("durationMs", 0)) >= min_ms
    ][:limit]
    out: dict[str, Any] = {"status": "success", "mode": mode, "service": svc, "count": len(traces), "traces": deepcopy(traces)}
    if warning:
        out["warning"] = warning
    return out


async def query_tempo_traces(
    service_name: str,
    limit: int = 10,
    min_duration_ms: int = 0,
    use_mock: bool = False,
) -> dict[str, Any]:
    """Query Grafana Tempo traces for a service with safe In-Memory fallback."""
    svc = (service_name or "").strip()
    if not svc:
        raise ValueError("service_name cannot be empty")
    clamped_limit, clamped_min = max(1, min(int(limit), 50)), max(0, int(min_duration_ms))
    if use_mock or not settings.sre_live_enabled:
        return _mock_tempo(svc, clamped_limit, clamped_min, mode="mock")

    params: dict[str, Any] = {"tags": f"service.name={svc}", "limit": clamped_limit}
    if clamped_min > 0:
        params["minDuration"] = f"{clamped_min}ms"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.tempo_url.rstrip('/')}/api/search", params=params)
            resp.raise_for_status()
            traces = resp.json().get("traces") or []
            return {"status": "success", "mode": "live", "service": svc, "count": len(traces), "traces": traces[:clamped_limit]}
    except Exception as exc:
        return _mock_tempo(svc, clamped_limit, clamped_min, mode="mock_fallback", warning=str(exc))


def _build_graph(edges: list[dict[str, Any]], service_name: str | None, mode: str, warning: str | None = None) -> dict[str, Any]:
    target = (service_name or "").strip().lower()
    filtered = [e for e in edges if not target or target in (e.get("source", "").lower(), e.get("target", "").lower())]
    nodes = sorted({n for e in filtered for n in (e.get("source", ""), e.get("target", "")) if n})
    unhealthy = [e for e in filtered if float(e.get("error_rate", 0.0)) > 0.05 or float(e.get("p95_ms", 0.0)) > 1000.0]
    out: dict[str, Any] = {
        "status": "success",
        "mode": mode,
        "service": service_name or "*",
        "health_status": "degraded" if unhealthy else "healthy",
        "nodes": nodes,
        "edges": deepcopy(filtered),
        "unhealthy_edges": deepcopy(unhealthy),
    }
    if warning:
        out["warning"] = warning
    return out


async def check_service_graph(service_name: str | None = None, use_mock: bool = False) -> dict[str, Any]:
    """Inspect service-to-service dependency health from Prometheus/Tempo service graph."""
    if use_mock or not settings.sre_live_enabled:
        return _build_graph(_mock_store["graph_edges"], service_name, mode="mock")

    prom = await query_prometheus_instant("traces_service_graph_request_total", use_mock=False)
    if prom.get("mode") != "live":
        return _build_graph(_mock_store["graph_edges"], service_name, mode="mock_fallback", warning=prom.get("warning"))
    live_edges = [
        {
            "source": i.get("metric", {}).get("client", "unknown"),
            "target": i.get("metric", {}).get("server", "unknown"),
            "rps": float((i.get("value") or [0, "0"])[1]),
            "error_rate": 0.0,
            "p95_ms": 0.0,
        }
        for i in prom.get("data", {}).get("result", [])
    ]
    return _build_graph(live_edges, service_name, mode="live")

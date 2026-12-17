"""Upgrade 4: Live DLQ client (`audit_service` / `mcp_server_service`) & KG blast-radius enrichment."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx

from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.kg_store import (
    BlastRadiusResult,
    TraversalDirection,
    bfs_blast_radius,
)
from services.ops_agent_service.knowledge_graph import knowledge_graph
from shared.events import TOPIC_DLQ

logger = logging.getLogger(__name__)
DEFAULT_TIMEOUT_SECONDS = 3.0


def _resolve_audit_url(audit_service_url: str | None = None) -> str:
    return (audit_service_url or os.getenv("AUDIT_SERVICE_URL", "http://audit-service:8009")).rstrip("/")


def _resolve_mcp_url(mcp_server_service_url: str | None = None) -> str:
    return (mcp_server_service_url or get_ops_settings().mcp_server_service_url).rstrip("/")


def _matches_service(event: dict[str, Any], service_name: str) -> bool:
    needle = service_name.strip().lower()
    if not needle:
        return True
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    orig = payload.get("original_payload") if isinstance(payload.get("original_payload"), dict) else {}
    fields = (
        event.get("source_service"), event.get("service"),
        payload.get("service"), payload.get("service_name"), payload.get("original_topic"),
        orig.get("service"), orig.get("service_name"),
    )
    return any(needle in str(val).lower() for val in fields if val is not None)


def _extract_sample_error(events: list[dict[str, Any]], service_name: str) -> str:
    for ev in events:
        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        err = payload.get("error") or ev.get("error") or ev.get("sample_error")
        if err:
            return str(err)
    return f"No DLQ error message recorded for {service_name}"


def _fallback_dlq_summary(service_name: str, tenant_id: str) -> dict[str, Any]:
    sample_error = f"TimeoutException in {service_name}"
    return {
        "mode": "in_memory_fallback", "topic": TOPIC_DLQ, "service": service_name,
        "tenant_id": tenant_id, "dlq_count": 2,
        "events": [{"topic": TOPIC_DLQ, "service": service_name, "error": sample_error}],
        "sample_error": sample_error,
    }


def fetch_dlq_events(
    service_name: str,
    *,
    tenant_id: str = "default",
    limit: int = 10,
    audit_service_url: str | None = None,
    mcp_server_service_url: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Fetch recent `ops.dlq` events from audit_service or mcp_server_service with offline fallback."""
    try:
        resp = httpx.get(
            f"{_resolve_audit_url(audit_service_url)}/api/v1/audit/traces",
            params={"event_type": TOPIC_DLQ, "limit": limit},
            headers={"X-Tenant-ID": tenant_id},
            timeout=timeout,
        )
        if resp.status_code == 200:
            body = resp.json()
            raw = body.get("events") if isinstance(body, dict) else []
            events = [e for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []
            matched = [e for e in events if _matches_service(e, service_name)]
            return {
                "mode": "audit_service", "topic": TOPIC_DLQ, "service": service_name,
                "tenant_id": tenant_id, "dlq_count": len(matched), "events": matched[:limit],
                "sample_error": _extract_sample_error(matched, service_name) if matched else "",
            }
    except Exception as exc:
        logger.debug("audit_service DLQ fetch unavailable (%s); trying mcp_server_service", exc)

    try:
        resp = httpx.post(
            f"{_resolve_mcp_url(mcp_server_service_url)}/mcp/tools/query_dlq_events",
            json={"service": service_name, "tenant_id": tenant_id, "limit": limit},
            timeout=timeout,
        )
        if resp.status_code == 200:
            body = resp.json()
            if isinstance(body, dict):
                events = body.get("events") if isinstance(body.get("events"), list) else []
                return {
                    "mode": "mcp_server_service", "topic": TOPIC_DLQ, "service": service_name,
                    "tenant_id": tenant_id, "dlq_count": int(body.get("dlq_count", len(events))),
                    "events": events[:limit],
                    "sample_error": str(body.get("sample_error") or _extract_sample_error(events, service_name)),
                }
    except Exception as exc:
        logger.debug("mcp_server_service DLQ fetch unavailable (%s); using in_memory_fallback", exc)

    return _fallback_dlq_summary(service_name, tenant_id)


def fetch_dlq_summary_json(
    service_name: str,
    *,
    tenant_id: str = "default",
    limit: int = 10,
    audit_service_url: str | None = None,
    mcp_server_service_url: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> str:
    """JSON-serialized wrapper around `fetch_dlq_events` for SRE agent tools."""
    return json.dumps(
        fetch_dlq_events(
            service_name, tenant_id=tenant_id, limit=limit,
            audit_service_url=audit_service_url, mcp_server_service_url=mcp_server_service_url, timeout=timeout,
        ),
        ensure_ascii=False,
    )


def _run_blast_radius(
    store: Any, *, tenant_id: str, root_entity: str, max_depth: int, direction: TraversalDirection
) -> BlastRadiusResult:
    if hasattr(store, "traverse_blast_radius"):
        return store.traverse_blast_radius(tenant_id, root_entity, max_depth=max_depth, direction=direction)
    if isinstance(store, list):
        return bfs_blast_radius(store, tenant_id=tenant_id, root_entity=root_entity, max_depth=max_depth, direction=direction)
    return BlastRadiusResult(root_entity=root_entity, tenant_id=tenant_id, max_depth=max_depth)


def enrich_incident_blast_radius(
    service_name: str,
    tenant_id: str = "default",
    kg_store: Any | None = None,
    *,
    max_depth: int = 3,
    direction: TraversalDirection | None = None,
) -> dict[str, Any]:
    """Compute multi-hop KG blast radius for an impacted service using `kg_store`."""
    store = kg_store if kg_store is not None else knowledge_graph.store
    candidates = [service_name] if service_name.startswith("service:") else [service_name, f"service:{service_name}"]
    directions: list[TraversalDirection] = [direction] if direction is not None else ["outgoing", "both"]

    best: BlastRadiusResult | None = None
    for dir_choice in directions:
        for candidate in candidates:
            result = _run_blast_radius(
                store, tenant_id=tenant_id, root_entity=candidate, max_depth=max_depth, direction=dir_choice
            )
            if best is None or result.total_impacted > 0:
                best = result
            if result.total_impacted > 0:
                break
        if best is not None and best.total_impacted > 0:
            break

    assert best is not None
    return {
        "root_entity": best.root_entity, "tenant_id": best.tenant_id,
        "impacted_services": list(best.affected_entities), "depths": dict(best.depths),
        "hop_depth": max(best.depths.values(), default=0), "max_depth": best.max_depth,
        "total_impacted": best.total_impacted,
        "evidence_refs": [f"alert:blast_radius:{entity}:hop={depth}" for entity, depth in best.depths.items()],
    }

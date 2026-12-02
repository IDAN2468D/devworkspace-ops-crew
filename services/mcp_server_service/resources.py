from __future__ import annotations

import re
from typing import Any

import httpx

from services.mcp_server_service.config import get_mcp_server_settings
from shared.rbac import Role, check_mcp_resource_permission

settings = get_mcp_server_settings()


async def _fetch_json(url: str, *, params: dict[str, Any] | None = None, tenant_id: str = "default") -> Any:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url, params=params, headers={"X-Tenant-ID": tenant_id})
        resp.raise_for_status()
        return resp.json()


async def read_specs_list_resource(tenant_id: str = "default") -> dict[str, Any]:
    """Return indexed SPEC documents for MCP resource workspace://specs/list."""
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/specs"
    try:
        data = await _fetch_json(url, params={"q": "SPEC", "tenant_id": tenant_id, "size": 20}, tenant_id=tenant_id)
        return {"uri": "workspace://specs/list", "data": data}
    except Exception as exc:
        return {"uri": "workspace://specs/list", "data": {"hits": []}, "warning": str(exc)}


async def read_hitl_pending_resource(tenant_id: str = "default") -> dict[str, Any]:
    """Return pending HITL approvals for MCP resource workspace://hitl/pending."""
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/pending"
    try:
        return {"uri": "workspace://hitl/pending", "data": await _fetch_json(url, tenant_id=tenant_id)}
    except Exception as exc:
        return {"uri": "workspace://hitl/pending", "data": [], "warning": str(exc)}


async def read_metrics_summary_resource(tenant_id: str = "default") -> dict[str, Any]:
    """Return audit & metrics summary for MCP resource workspace://metrics/summary."""
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/reports/summary"
    try:
        return {"uri": "workspace://metrics/summary", "data": await _fetch_json(url, tenant_id=tenant_id)}
    except Exception as exc:
        return {"uri": "workspace://metrics/summary", "data": {}, "warning": str(exc)}


async def read_spec_by_id_resource(doc_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Return full content and metadata of a SPEC document by doc_id."""
    uri = f"workspace://specs/{doc_id}"
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/specs"
    try:
        payload = await _fetch_json(url, params={"q": doc_id, "tenant_id": tenant_id, "size": 5}, tenant_id=tenant_id)
        hits = payload.get("hits", []) if isinstance(payload, dict) else []
        exact = next(
            (h for h in hits if h.get("id") == doc_id or (h.get("source") or {}).get("doc_id") == doc_id),
            None,
        )
        return {"uri": uri, "doc_id": doc_id, "data": exact or payload}
    except Exception as exc:
        return {"uri": uri, "doc_id": doc_id, "data": None, "warning": str(exc)}


async def read_hitl_action_resource(action_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Return details, status, and payload of a specific HITL action."""
    uri = f"workspace://hitl/{action_id}"
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/{action_id}"
    try:
        return {"uri": uri, "action_id": action_id, "data": await _fetch_json(url, tenant_id=tenant_id)}
    except Exception as exc:
        return {"uri": uri, "action_id": action_id, "data": None, "warning": str(exc)}


async def read_events_by_topic_resource(topic: str, tenant_id: str = "default") -> dict[str, Any]:
    """Return the latest 20 events from a given Kafka/Elasticsearch topic."""
    uri = f"workspace://events/topic/{topic}"
    url = f"{settings.search_service_url.rstrip('/')}/api/v1/search/events"
    try:
        data = await _fetch_json(url, params={"q": topic, "size": 20}, tenant_id=tenant_id)
        return {"uri": uri, "topic": topic, "data": data}
    except Exception as exc:
        return {"uri": uri, "topic": topic, "data": {"hits": []}, "warning": str(exc)}


STATIC_RESOURCES: dict[str, dict[str, Any]] = {
    "workspace://specs/list": {"fn": read_specs_list_resource, "description": "Indexed SPEC documents"},
    "workspace://hitl/pending": {"fn": read_hitl_pending_resource, "description": "Pending HITL actions"},
    "workspace://metrics/summary": {"fn": read_metrics_summary_resource, "description": "Audit & metrics summary"},
}

RESOURCE_REGISTRY = STATIC_RESOURCES

RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {
        "uriTemplate": "workspace://specs/{doc_id}",
        "name": "spec_document",
        "description": "Full content and metadata of an indexed SPEC document",
        "mimeType": "application/json",
        "minRole": Role.VIEWER.value,
        "pattern": re.compile(r"^workspace://specs/(?P<doc_id>[a-zA-Z0-9._-]+)$"),
        "fn": read_spec_by_id_resource,
    },
    {
        "uriTemplate": "workspace://hitl/{action_id}",
        "name": "hitl_action",
        "description": "Details, status, and payload of a HITL action",
        "mimeType": "application/json",
        "minRole": Role.VIEWER.value,
        "pattern": re.compile(r"^workspace://hitl/(?P<action_id>[a-zA-Z0-9_-]+)$"),
        "fn": read_hitl_action_resource,
    },
    {
        "uriTemplate": "workspace://events/topic/{topic}",
        "name": "topic_events",
        "description": "Latest 20 events from a given Kafka/Elasticsearch topic",
        "mimeType": "application/json",
        "minRole": Role.DEVELOPER.value,
        "pattern": re.compile(r"^workspace://events/topic/(?P<topic>[a-zA-Z0-9._-]+)$"),
        "fn": read_events_by_topic_resource,
    },
]


def list_static_resources() -> list[dict[str, Any]]:
    """Return MCP resources/list metadata for static resources."""
    return [{"uri": uri, "description": meta["description"]} for uri, meta in STATIC_RESOURCES.items()]


def list_resource_templates() -> list[dict[str, Any]]:
    """Return MCP resources/templates/list metadata for dynamic URI templates."""
    return [
        {k: tpl[k] for k in ("uriTemplate", "name", "description", "mimeType")}
        for tpl in RESOURCE_TEMPLATES
    ]


async def read_resource(
    uri: str,
    *,
    role: Role | str = Role.DEVELOPER,
    tenant_id: str = "default",
) -> tuple[str, dict[str, Any]]:
    """Resolve a static or dynamic MCP resource URI with RBAC enforcement."""
    if not check_mcp_resource_permission(role, uri):
        raise PermissionError(f"Role '{role}' is forbidden from MCP resource '{uri}'")
    static_entry = STATIC_RESOURCES.get(uri)
    if static_entry:
        return uri, await static_entry["fn"](tenant_id=tenant_id)
    for tpl in RESOURCE_TEMPLATES:
        match = tpl["pattern"].match(uri)
        if match:
            return tpl["uriTemplate"], await tpl["fn"](**match.groupdict(), tenant_id=tenant_id)
    raise LookupError(f"Unknown MCP resource '{uri}'")

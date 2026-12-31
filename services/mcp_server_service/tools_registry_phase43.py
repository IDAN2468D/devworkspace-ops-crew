"""Phase 43 MCP tool spec: #89 second_brain_graph_ops (88 -> 89) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_second_brain import (
    BRAIN_ADMIN_ROLES,
    BRAIN_ALLOWED_ACTIONS,
    BRAIN_WRITE_ROLES,
    PHASE43_STRICT_TENANT_TOOLS,
    second_brain_graph_ops,
)
from shared.schemas_phase43_second_brain import MAX_DEPTH, MAX_NODES, MAX_SOURCE_BYTES

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE43_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "second_brain_graph_ops": {
        "fn": second_brain_graph_ops,
        "description": (
            "Second Brain & Knowledge Graph Ops (#89, Agent #50): 100% free local SQLite "
            "graph with strict tenant_id isolation, SSRF-safe public https:// URL guard "
            "(403 BRAIN_SOURCE_DENIED), MAX_SOURCE_BYTES=32768, PII/secret redaction, "
            "<untrusted_data source=\"brain_source\"> wrapping, bounded BFS path search "
            "(MAX_DEPTH=3 BRAIN_DEPTH_EXCEEDED, MAX_NODES=50), contradiction detection, "
            "weekly digest, and HITL v2 proposals (ingest MEDIUM operator+, merge HIGH "
            "operator+, prune CRITICAL admin-only allow_auto_approve=False ttl=600)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": sorted(BRAIN_ALLOWED_ACTIONS), "default": "query"},
                "query": {"type": "string", "default": "", "maxLength": 512},
                "source_url": {"type": "string", "maxLength": 2048},
                "source_text": {"type": "string", "default": "", "maxLength": MAX_SOURCE_BYTES},
                "title": {"type": "string", "default": "", "maxLength": 256},
                "node_id": {"type": "string", "default": "", "maxLength": 128},
                "source_node_id": {"type": "string", "default": "", "maxLength": 128},
                "target_node_id": {"type": "string", "default": "", "maxLength": 128},
                "merge_node_ids": {"type": "array", "items": {"type": "string"}, "default": []},
                "relation": {"type": "string", "default": "related_to", "maxLength": 64},
                "depth": {"type": "integer", "default": 2, "minimum": 0, "maximum": MAX_DEPTH},
                "limit_nodes": {"type": "integer", "default": 20, "minimum": 1, "maximum": MAX_NODES},
                "days": {"type": "integer", "default": 7, "minimum": 1, "maximum": 365},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 128},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase43_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 43 MCP tool second_brain_graph_ops."""
    if tool_name != "second_brain_graph_ops":
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "query").strip().lower()
    if act == "prune":
        return normalized in BRAIN_ADMIN_ROLES
    if act in ("ingest", "merge"):
        return normalized in BRAIN_WRITE_ROLES
    return True


__all__ = ["PHASE43_STRICT_TENANT_TOOLS", "PHASE43_TOOL_SPECS", "check_phase43_tool_role"]

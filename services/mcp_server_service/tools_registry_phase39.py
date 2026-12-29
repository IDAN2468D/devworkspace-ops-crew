"""Phase 39 MCP tool spec: #85 k8s_cluster_ops (84 -> 85) + strict tenant tool set."""

from typing import Any

from services.mcp_server_service.tools_k8s_ops import (
    K8S_RESTART_ROLES,
    K8S_SCALE_ROLES,
    k8s_cluster_ops,
)
from shared import schemas_phase39_k8s as s

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE39_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({
    "k8s_cluster_ops",
})

PHASE39_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "k8s_cluster_ops": {
        "fn": k8s_cluster_ops,
        "description": (
            "Kubernetes Cluster Ops MCP (#85, Agent #46, Zero-Trust): bounded read-only inspection "
            "(`status`, `pods`, `logs`, `events`, `deployments`) across allowlisted namespaces only, "
            "with secret/PII redaction and <untrusted_data> wrapping; plus HITL-gated write proposals "
            "`propose_restart` (HIGH, operator+) and `propose_scale` (CRITICAL, admin only, 1..5 replicas, "
            "allow_auto_approve=false, ttl=600s, AuditLedgerSigner)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": list(s.K8S_ALLOWED_ACTIONS),
                    "default": "status",
                },
                "namespace": {"type": "string", "default": "devworkspace-ops-crew", "maxLength": 63},
                "pod_name": {"type": "string", "default": "", "maxLength": 253},
                "deployment_name": {"type": "string", "default": "", "maxLength": 253},
                "container": {"type": "string", "default": "", "maxLength": 128},
                "tail_lines": {"type": "integer", "default": 50, "minimum": 1, "maximum": s.MAX_LOG_LINES},
                "limit": {"type": "integer", "default": s.MAX_ITEMS, "minimum": 1, "maximum": s.MAX_ITEMS},
                "replicas": {"type": ["integer", "null"], "default": None, "minimum": s.SCALE_MIN, "maximum": s.SCALE_MAX},
                "reason": {"type": "string", "default": "", "maxLength": 500},
                "resource": {"type": "string", "default": "", "maxLength": 64},
                "verb": {"type": "string", "default": "get", "maxLength": 32},
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}


def check_phase39_tool_role(role: str, tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    """Enforce operation-level RBAC for Phase 39 MCP tools."""
    if tool_name != "k8s_cluster_ops":
        return True
    normalized = (role or "viewer").strip().lower()
    act = str((arguments or {}).get("action") or "status").strip().lower()
    if act == "propose_scale":
        return normalized in K8S_SCALE_ROLES
    if act == "propose_restart":
        return normalized in K8S_RESTART_ROLES
    return True


__all__ = ["PHASE39_STRICT_TENANT_TOOLS", "PHASE39_TOOL_SPECS", "check_phase39_tool_role"]

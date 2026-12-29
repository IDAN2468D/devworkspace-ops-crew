"""Pydantic v2 schemas, constants, and typed errors for Phase 39 — Kubernetes Cluster Ops MCP."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

ALLOWED_NAMESPACES: frozenset[str] = frozenset({"devworkspace-ops-crew", "socialflow", "wanderlust", "default"})
DENIED_RESOURCES: frozenset[str] = frozenset({"secrets", "secret", "configmaps", "configmap", "kube-system"})
DENIED_VERBS: frozenset[str] = frozenset({"exec", "delete", "apply", "edit", "patch"})
MAX_LOG_LINES, MAX_ITEMS, MAX_TIMEOUT_SECONDS, SCALE_MIN, SCALE_MAX = 100, 30, 15, 1, 5
K8S_READ_ONLY_ACTIONS: tuple[str, ...] = ("status", "pods", "logs", "events", "deployments")
K8S_WRITE_ACTIONS: tuple[str, ...] = ("propose_restart", "propose_scale")
K8S_ALLOWED_ACTIONS: tuple[str, ...] = (*K8S_READ_ONLY_ACTIONS, *K8S_WRITE_ACTIONS)
K8S_RESTART_APPROVAL_ACTION, K8S_SCALE_APPROVAL_ACTION = "k8s_rollout_restart", "k8s_scale_deployment"
K8S_RESTART_RISK_LEVEL, K8S_SCALE_RISK_LEVEL, K8S_SCALE_TTL_SECONDS = "HIGH", "CRITICAL", 600
K8S_UNTRUSTED_SOURCE = "k8s_cluster"
ERROR_RESOURCE_DENIED, ERROR_LIMIT_EXCEEDED, ERROR_SCALE_OUT_OF_BOUNDS = "K8S_RESOURCE_DENIED", "K8S_LIMIT_EXCEEDED", "K8S_SCALE_OUT_OF_BOUNDS"
K8sActionType = Literal["status", "pods", "logs", "events", "deployments", "propose_restart", "propose_scale"]
K8sResultStatus = Literal["ok", "pending_hitl", "blocked", "error"]


class K8sOpsError(Exception):
    """Base error carrying machine-readable error code and HTTP status."""
    def __init__(self, message: str, *, code: str, status_code: int) -> None:
        super().__init__(message); self.code, self.status_code = code, status_code  # noqa: E702


class K8sResourceDeniedError(K8sOpsError, PermissionError):
    """Raised (HTTP 403) when namespace, resource, or verb violates Zero-Trust allowlist."""
    def __init__(self, message: str, *, code: str = ERROR_RESOURCE_DENIED) -> None:
        super().__init__(message, code=code, status_code=403)


class K8sLimitExceededError(K8sOpsError, ValueError):
    """Raised (HTTP 400) when tail_lines, limit, or timeout exceeds hard ceilings."""
    def __init__(self, message: str, *, code: str = ERROR_LIMIT_EXCEEDED) -> None:
        super().__init__(message, code=code, status_code=400)


class K8sScaleOutOfBoundsError(K8sOpsError, ValueError):
    """Raised (HTTP 400) when requested replicas fall outside [SCALE_MIN, SCALE_MAX]."""
    def __init__(self, message: str, *, code: str = ERROR_SCALE_OUT_OF_BOUNDS) -> None:
        super().__init__(message, code=code, status_code=400)


def _norm(value: Any) -> str: return str(value or "").strip().lower()


class K8sOpsRequest(BaseModel):
    """Validated Kubernetes cluster ops request with strict Zero-Trust bounds."""
    run_id: str = Field(default_factory=lambda: f"k8s_{uuid4().hex[:12]}"); tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    action: K8sActionType = "status"; namespace: str = Field(default="devworkspace-ops-crew", min_length=1, max_length=63)  # noqa: E702
    resource: str = Field(default="pods", max_length=64); verb: str = Field(default="get", max_length=32)  # noqa: E702
    pod_name: str | None = Field(default=None, max_length=253); deployment_name: str | None = Field(default=None, max_length=253)  # noqa: E702
    container: str | None = Field(default=None, max_length=128); label_selector: str | None = Field(default=None, max_length=256)  # noqa: E702
    tail_lines: int = Field(default=50, ge=1); limit: int = Field(default=MAX_ITEMS, ge=1)  # noqa: E702
    timeout_seconds: float = Field(default=float(MAX_TIMEOUT_SECONDS), gt=0); replicas: int | None = None; reason: str = Field(default="", max_length=500)  # noqa: E702

    @field_validator("action", mode="before")
    @classmethod
    def _val_action(cls, v: Any) -> str:
        if (clean := _norm(v)) not in K8S_ALLOWED_ACTIONS:
            raise ValueError(f"Unsupported k8s action: {clean}")
        return clean

    @field_validator("namespace")
    @classmethod
    def _val_namespace(cls, v: str) -> str:
        if (ns := _norm(v)) in DENIED_RESOURCES or ns not in ALLOWED_NAMESPACES:
            raise ValueError(f"{ERROR_RESOURCE_DENIED}: namespace '{ns}' is not allowlisted.")
        return ns

    @field_validator("resource")
    @classmethod
    def _val_resource(cls, v: str) -> str:
        res = _norm(v)
        if any(p in DENIED_RESOURCES or p in DENIED_VERBS for p in res.split("/") if p):
            raise ValueError(f"{ERROR_RESOURCE_DENIED}: resource '{res}' is denied.")
        return res

    @field_validator("verb")
    @classmethod
    def _val_verb(cls, v: str) -> str:
        if (verb := _norm(v)) in DENIED_VERBS:
            raise ValueError(f"{ERROR_RESOURCE_DENIED}: verb '{verb}' is denied.")
        return verb

    @field_validator("tail_lines", "limit", "timeout_seconds")
    @classmethod
    def _val_bounds(cls, v: int | float, info: Any) -> int | float:
        cap = {"tail_lines": MAX_LOG_LINES, "limit": MAX_ITEMS, "timeout_seconds": MAX_TIMEOUT_SECONDS}[info.field_name]
        if v > cap:
            raise ValueError(f"{ERROR_LIMIT_EXCEEDED}: {info.field_name} ({v}) > {cap}.")
        return v

    @field_validator("replicas")
    @classmethod
    def _val_replicas(cls, v: int | None) -> int | None:
        if v is not None and not (SCALE_MIN <= v <= SCALE_MAX):
            raise ValueError(f"{ERROR_SCALE_OUT_OF_BOUNDS}: replicas ({v}) outside [{SCALE_MIN}, {SCALE_MAX}].")
        return v


class K8sPodSummary(BaseModel):
    """Structured pod health summary."""
    name: str; namespace: str; phase: str = "Unknown"; ready: bool = False; ready_containers: str = "0/0"  # noqa: E702
    restarts: int = Field(default=0, ge=0); node: str = ""; age: str = ""; reason: str = ""; healthy: bool = True  # noqa: E702


class K8sEventItem(BaseModel):
    """Structured Kubernetes event summary."""
    type: str = "Normal"; reason: str = ""; object_kind: str = ""; object_name: str = ""  # noqa: E702
    namespace: str = ""; count: int = Field(default=1, ge=1); message: str = ""; last_timestamp: str = ""  # noqa: E702


class K8sOpsResult(BaseModel):
    """Envelope returned by bounded read-only Kubernetes cluster inspection."""
    run_id: str = Field(default_factory=lambda: f"k8s_{uuid4().hex[:12]}"); tenant_id: str = "default"  # noqa: E702
    status: K8sResultStatus = "ok"; action: str = "status"; namespace: str = "devworkspace-ops-crew"; mode: str = "mock"  # noqa: E702
    pod_count: int = Field(default=0, ge=0); healthy_count: int = Field(default=0, ge=0); unhealthy_count: int = Field(default=0, ge=0); total_restarts: int = Field(default=0, ge=0)  # noqa: E702
    pods: list[K8sPodSummary] = Field(default_factory=list); unhealthy_pods: list[K8sPodSummary] = Field(default_factory=list)  # noqa: E702
    events: list[K8sEventItem] = Field(default_factory=list); deployments: list[dict[str, Any]] = Field(default_factory=list)  # noqa: E702
    logs_text: str = ""; summary_text: str = ""; wrapped_data: str = ""; redacted_entities: list[str] = Field(default_factory=list)  # noqa: E702
    executed_write: bool = False; duration_ms: int = Field(default=0, ge=0); error_code: str | None = None; created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))  # noqa: E702


__all__ = [
    "ALLOWED_NAMESPACES", "DENIED_RESOURCES", "DENIED_VERBS", "ERROR_LIMIT_EXCEEDED", "ERROR_RESOURCE_DENIED",
    "ERROR_SCALE_OUT_OF_BOUNDS", "K8S_ALLOWED_ACTIONS", "K8S_READ_ONLY_ACTIONS", "K8S_RESTART_APPROVAL_ACTION",
    "K8S_RESTART_RISK_LEVEL", "K8S_SCALE_APPROVAL_ACTION", "K8S_SCALE_RISK_LEVEL", "K8S_SCALE_TTL_SECONDS",
    "K8S_UNTRUSTED_SOURCE", "K8S_WRITE_ACTIONS", "MAX_ITEMS", "MAX_LOG_LINES", "MAX_TIMEOUT_SECONDS",
    "SCALE_MAX", "SCALE_MIN", "K8sActionType", "K8sEventItem", "K8sLimitExceededError", "K8sOpsError",
    "K8sOpsRequest", "K8sOpsResult", "K8sPodSummary", "K8sResourceDeniedError", "K8sResultStatus", "K8sScaleOutOfBoundsError",
]

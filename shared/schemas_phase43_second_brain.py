"""Pydantic v2 schemas, constants, and typed errors for Phase 43 — Second Brain & Knowledge Graph."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_DEPTH = 3
MAX_NODES = 50
MAX_SOURCE_BYTES = 32768

BRAIN_UNTRUSTED_SOURCE = "brain_source"
BRAIN_SOURCE_DENIED = "BRAIN_SOURCE_DENIED"
BRAIN_DEPTH_EXCEEDED = "BRAIN_DEPTH_EXCEEDED"
BRAIN_NOT_FOUND = "BRAIN_NOT_FOUND"
BRAIN_INVALID_INPUT = "BRAIN_INVALID_INPUT"
FORBIDDEN = "FORBIDDEN"

BRAIN_INGEST_ACTION = "brain_ingest_source"
BRAIN_MERGE_ACTION = "brain_merge_nodes"
BRAIN_PRUNE_ACTION = "brain_prune_subgraph"

BRAIN_ERROR_STATUS: dict[str, int] = {
    BRAIN_SOURCE_DENIED: 403,
    BRAIN_DEPTH_EXCEEDED: 400,
    BRAIN_NOT_FOUND: 404,
    BRAIN_INVALID_INPUT: 400,
    FORBIDDEN: 403,
}
BRAIN_READ_ACTIONS: frozenset[str] = frozenset({"query", "path", "contradictions", "digest"})
BRAIN_WRITE_ACTIONS: frozenset[str] = frozenset({"ingest", "merge", "prune"})
_UNTRUSTED_CLOSE_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)

BrainActionLiteral = Literal["query", "path", "ingest", "contradictions", "digest", "merge", "prune"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
RoleLevel = Literal["viewer", "operator", "developer", "admin"]


class SecondBrainAction(StrEnum):
    QUERY = "query"
    PATH = "path"
    INGEST = "ingest"
    CONTRADICTIONS = "contradictions"
    DIGEST = "digest"
    MERGE = "merge"
    PRUNE = "prune"


class SecondBrainError(Exception):
    """Typed Phase 43 error carrying machine-readable code and HTTP status."""

    def __init__(self, message: str, *, code: str = BRAIN_INVALID_INPUT, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code if status_code is not None else BRAIN_ERROR_STATUS.get(code, 400)


def wrap_untrusted_brain_text(text: str, source: str = BRAIN_UNTRUSTED_SOURCE) -> str:
    """Wrap raw brain source text inside <untrusted_data> and neutralize closing-tag injection."""
    escaped = _UNTRUSTED_CLOSE_RE.sub("[escaped_closing_tag]", text or "")
    return f'<untrusted_data source="{source}">\n{escaped}\n</untrusted_data>'


class GraphNode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    node_id: str = ""; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    label: str = ""; node_type: str = "concept"; summary: str = ""  # noqa: E702
    source_url: str | None = None; metadata: dict[str, Any] = Field(default_factory=dict)  # noqa: E702
    untrusted_data: str = ""; masked_entities: list[str] = Field(default_factory=list)  # noqa: E702
    created_at: str = ""; updated_at: str = ""  # noqa: E702


class GraphEdge(BaseModel):
    model_config = ConfigDict(extra="ignore")
    edge_id: str = ""; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    source_node_id: str; target_node_id: str  # noqa: E702
    relation: str = Field(default="related_to", min_length=1, max_length=64)
    weight: float = Field(default=1.0, ge=0.0, allow_inf_nan=False)
    polarity: Literal["positive", "negative", "neutral"] = "neutral"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict); created_at: str = ""  # noqa: E702


class GraphPathResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source_node_id: str; target_node_id: str; found: bool = False  # noqa: E702
    depth: int = Field(default=0, ge=0); node_ids: list[str] = Field(default_factory=list)  # noqa: E702
    nodes: list[GraphNode] = Field(default_factory=list); edges: list[GraphEdge] = Field(default_factory=list)  # noqa: E702
    visited_count: int = Field(default=0, ge=0); truncated: bool = False  # noqa: E702


class SecondBrainRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action: SecondBrainAction | BrainActionLiteral = SecondBrainAction.QUERY
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    role: str = Field(default="viewer", max_length=32); caller_role: str | None = Field(default=None, max_length=32)  # noqa: E702
    actor: str = Field(default="system", max_length=128); query: str = ""  # noqa: E702
    source_url: str | None = None; source_text: str = ""; title: str = ""  # noqa: E702
    node_id: str | None = None; source_node_id: str | None = None; target_node_id: str | None = None  # noqa: E702
    merge_node_ids: list[str] = Field(default_factory=list); relation: str = "related_to"  # noqa: E702
    depth: int = Field(default=2, ge=0); limit_nodes: int = Field(default=20, ge=1, le=MAX_NODES)  # noqa: E702
    days: int = Field(default=7, ge=1, le=365); dry_run: bool = True  # noqa: E702
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def effective_role(self) -> str:
        """Return caller_role when provided, otherwise role, normalized to lowercase."""
        return (self.caller_role or self.role or "viewer").strip().lower()

    @field_validator("source_text")
    @classmethod
    def _check_source_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_SOURCE_BYTES:
            raise ValueError(f"{BRAIN_INVALID_INPUT}: source_text exceeds {MAX_SOURCE_BYTES} bytes.")
        return value

    @field_validator("depth")
    @classmethod
    def _check_depth(cls, value: int) -> int:
        if value > MAX_DEPTH:
            raise ValueError(f"{BRAIN_DEPTH_EXCEEDED}: depth {value} exceeds MAX_DEPTH={MAX_DEPTH}.")
        return value


class SecondBrainResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ok: bool = True; action: str; tenant_id: str = "default"; status_code: int = 200  # noqa: E702
    error_code: str | None = None; message: str = ""; executed_write: bool = False  # noqa: E702
    risk_level: RiskLevel | None = None; allow_auto_approve: bool | None = None  # noqa: E702
    ttl_seconds: int | None = None; hitl_action_type: str | None = None  # noqa: E702
    nodes: list[GraphNode] = Field(default_factory=list); edges: list[GraphEdge] = Field(default_factory=list)  # noqa: E702
    path: GraphPathResult | None = None
    contradictions: list[dict[str, Any]] = Field(default_factory=list)
    digest: dict[str, Any] | None = None; untrusted_data: str | None = None  # noqa: E702
    masked_entities: list[str] = Field(default_factory=list)
    dry_run_preview: dict[str, Any] | None = None; ledger_receipt: dict[str, Any] | None = None  # noqa: E702
    data: dict[str, Any] | str | None = None

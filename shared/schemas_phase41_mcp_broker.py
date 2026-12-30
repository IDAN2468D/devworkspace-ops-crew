"""Pydantic v2 schemas, constants, and typed errors for Phase 41 — MCP Meta-Broker."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_TIMEOUT_SECONDS, MAX_RESPONSE_BYTES, MAX_TOOLS_PER_SERVER, RATE_LIMIT_PER_MIN = 15, 32768, 50, 30
MCP_BROKER_REGISTER_ACTION, MCP_BROKER_REMOVE_ACTION = "mcp_broker_register_server", "mcp_broker_remove_server"
MCP_BROKER_INVOKE_WRITE_ACTION, MCP_UNTRUSTED_SOURCE_PREFIX = "mcp_broker_invoke_write", "upstream_mcp"
MCP_UPSTREAM_DENIED, MCP_TOOL_SHADOWING, MCP_SCHEMA_DRIFT = "MCP_UPSTREAM_DENIED", "MCP_TOOL_SHADOWING", "MCP_SCHEMA_DRIFT"
MCP_WRITE_REQUIRES_HITL, MCP_RATE_LIMITED, MCP_SERVER_NOT_FOUND = "MCP_WRITE_REQUIRES_HITL", "MCP_RATE_LIMITED", "MCP_SERVER_NOT_FOUND"
MCP_SERVER_QUARANTINED, MCP_RESPONSE_TOO_LARGE = "MCP_SERVER_QUARANTINED", "MCP_RESPONSE_TOO_LARGE"
MCP_UPSTREAM_ERROR, FORBIDDEN = "MCP_UPSTREAM_ERROR", "FORBIDDEN"

MCP_ERROR_STATUS: dict[str, int] = {
    MCP_UPSTREAM_DENIED: 403, MCP_TOOL_SHADOWING: 403, MCP_SCHEMA_DRIFT: 409,
    MCP_WRITE_REQUIRES_HITL: 403, MCP_RATE_LIMITED: 429, MCP_SERVER_NOT_FOUND: 404,
    MCP_SERVER_QUARANTINED: 409, MCP_RESPONSE_TOO_LARGE: 502, MCP_UPSTREAM_ERROR: 502,
    FORBIDDEN: 403,
}

_SERVER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
_UNTRUSTED_CLOSE_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)
_RAW_SECRET_REF_RE = re.compile(
    r"(?:^Bearer\s+|\b(?:sk-|ghp_|github_pat_|xox[baprs]-|AIza|AKIA)|eyJ[A-Za-z0-9_-]{8,}\.|api[_-]?key=|token=|\s)",
    re.I,
)
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class McpBrokerAction(StrEnum):
    LIST_SERVERS = "list_servers"; HEALTH = "health"; DISCOVER_TOOLS = "discover_tools"  # noqa: E702
    INVOKE_READ = "invoke_read"; PROPOSE_INVOKE_WRITE = "propose_invoke_write"  # noqa: E702
    PROPOSE_REGISTER_SERVER = "propose_register_server"; PROPOSE_REMOVE_SERVER = "propose_remove_server"  # noqa: E702


class ServerStatus(StrEnum):
    ACTIVE = "active"; QUARANTINED = "quarantined"; DISABLED = "disabled"  # noqa: E702


class McpBrokerError(Exception):
    """MCP Meta-Broker error carrying machine-readable code and HTTP status."""

    def __init__(self, message: str, *, code: str = MCP_UPSTREAM_ERROR, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code if status_code is not None else MCP_ERROR_STATUS.get(code, 502)


def _now() -> datetime:
    return datetime.now(UTC)


def validate_server_id(server_id: str) -> str:
    clean = (server_id or "").strip().lower()
    if not _SERVER_ID_RE.match(clean):
        raise McpBrokerError(f"{MCP_UPSTREAM_DENIED}: invalid server_id '{clean}'.", code=MCP_UPSTREAM_DENIED)
    return clean


def validate_vault_secret_ref(vault_secret_ref: str) -> str:
    clean = (vault_secret_ref or "").strip()
    if not clean or len(clean) > 256 or _RAW_SECRET_REF_RE.search(clean):
        raise McpBrokerError(f"{MCP_UPSTREAM_DENIED}: vault_secret_ref must be a pointer, never a raw secret.", code=MCP_UPSTREAM_DENIED)
    return clean


def namespaced_tool_name(server_id: str, raw_name: str) -> str:
    safe_server, clean_raw = validate_server_id(server_id), (raw_name or "").strip()
    if not clean_raw or "::" in clean_raw or any(ch.isspace() for ch in clean_raw):
        raise McpBrokerError(f"{MCP_TOOL_SHADOWING}: invalid raw tool name.", code=MCP_TOOL_SHADOWING)
    return f"ext::{safe_server}::{clean_raw}"


def wrap_untrusted_upstream(server_id: str, text: str) -> str:
    safe_server = validate_server_id(server_id)
    escaped = _UNTRUSTED_CLOSE_RE.sub("[escaped_closing_tag]", text or "")
    return f'<untrusted_data source="{MCP_UNTRUSTED_SOURCE_PREFIX}:{safe_server}">\n{escaped}\n</untrusted_data>'


class UpstreamToolSummary(BaseModel):
    namespaced_name: str; raw_name: str; description: str = ""  # noqa: E702
    input_schema: dict[str, Any] = Field(default_factory=dict)
    read_only: bool = False; risk_level: str = "HIGH"  # noqa: E702


class UpstreamServerRecord(BaseModel):
    """Tenant-scoped upstream server record storing vault_secret_ref only (never raw keys)."""
    model_config = ConfigDict(extra="forbid")
    server_id: str; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    endpoint_url: str = Field(..., min_length=1, max_length=1024)
    transport: Literal["streamable_http"] = "streamable_http"
    vault_secret_ref: str = Field(..., min_length=1, max_length=256)
    description: str = Field(default="", max_length=500); status: ServerStatus = ServerStatus.ACTIVE  # noqa: E702
    read_only_allowlist: list[str] = Field(default_factory=list)
    pinned_schema_hash: str = Field(default="", max_length=128)
    timeout_seconds: int = Field(default=MAX_TIMEOUT_SECONDS, ge=1, le=MAX_TIMEOUT_SECONDS)
    max_tools: int = Field(default=MAX_TOOLS_PER_SERVER, ge=1, le=MAX_TOOLS_PER_SERVER)
    created_at: datetime = Field(default_factory=_now); updated_at: datetime = Field(default_factory=_now)  # noqa: E702

    @field_validator("server_id", mode="before")
    @classmethod
    def _val_server_id(cls, value: str) -> str:
        return validate_server_id(value)

    @field_validator("vault_secret_ref", mode="before")
    @classmethod
    def _val_vault_ref(cls, value: str) -> str:
        return validate_vault_secret_ref(value)


class McpBrokerRequest(BaseModel):
    action: McpBrokerAction; tenant_id: str = Field(default="default", min_length=1, max_length=128)  # noqa: E702
    server_id: str | None = None; tool_name: str | None = None  # noqa: E702
    arguments: dict[str, Any] = Field(default_factory=dict)
    endpoint_url: str | None = None; transport: str = "streamable_http"  # noqa: E702
    vault_secret_ref: str | None = None; description: str = ""  # noqa: E702
    read_only_allowlist: list[str] = Field(default_factory=list)
    timeout_seconds: int = Field(default=MAX_TIMEOUT_SECONDS, ge=1, le=MAX_TIMEOUT_SECONDS)
    risk_level: RiskLevel = "HIGH"; reason: str = ""; user_role: str = "viewer"; actor: str = "system"  # noqa: E702


class McpBrokerResult(BaseModel):
    ok: bool = True; action: str; tenant_id: str; server_id: str | None = None  # noqa: E702
    status_code: int = 200; error_code: str | None = None; message: str = ""  # noqa: E702
    executed_write: bool = False; risk_level: str | None = None  # noqa: E702
    allow_auto_approve: bool | None = None; ttl_seconds: int | None = None  # noqa: E702
    pinned_schema_hash: str | None = None
    servers: list[UpstreamServerRecord] = Field(default_factory=list)
    tools: list[UpstreamToolSummary] = Field(default_factory=list)
    data: dict[str, Any] | str | None = None; masked_entities: list[str] = Field(default_factory=list)  # noqa: E702
    dry_run_preview: dict[str, Any] | None = None; ledger_receipt: dict[str, Any] | None = None  # noqa: E702

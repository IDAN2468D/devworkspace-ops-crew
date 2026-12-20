"""Pydantic v2 schemas for Phase 18 — Local PC Ops Bridge (Layer 1)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

PCActionType = Literal[
    "pc_system_stats",
    "pc_list_files",
    "pc_read_file",
    "pc_file_organize",
    "pc_app_launch",
    "pc_powershell_run",
    "pc_kill",
]

PCExecutionStatus = Literal["ok", "dry_run", "blocked", "error", "killed"]


class PCBridgeHealth(BaseModel):
    """Health and capability snapshot returned by GET /health."""

    status: Literal["ok", "killed", "degraded"] = "ok"
    hostname: str
    os_version: str
    killed: bool = False
    allowed_roots: list[str] = Field(default_factory=list)
    allowed_apps: list[str] = Field(default_factory=list)


class PCFileListRequest(BaseModel):
    """Request to list files inside an allowlisted directory."""

    root_path: str = Field(..., min_length=1, max_length=512)
    pattern: str = Field(default="*", min_length=1, max_length=128)
    max_entries: int = Field(default=100, ge=1, le=500)


class PCFileReadRequest(BaseModel):
    """Request to read text from an allowlisted file (capped at 64KB)."""

    file_path: str = Field(..., min_length=1, max_length=512)
    max_bytes: int = Field(default=65536, ge=1, le=65536)


class PCFileMoveRequest(BaseModel):
    """Request to move or organize a file between allowlisted roots."""

    source_path: str = Field(..., min_length=1, max_length=512)
    dest_path: str = Field(..., min_length=1, max_length=512)
    dry_run: bool = True


class PCAppLaunchRequest(BaseModel):
    """Request to launch an allowlisted desktop application."""

    app_name: str = Field(..., min_length=1, max_length=64)
    args: list[str] = Field(default_factory=list, max_length=16)
    dry_run: bool = True


class PCPowerShellRequest(BaseModel):
    """Request to run a governed PowerShell alias (never arbitrary shell text)."""

    command_alias: str = Field(..., min_length=1, max_length=64)
    args: list[str] = Field(default_factory=list, max_length=16)
    timeout_seconds: int = Field(default=30, ge=1, le=30)
    dry_run: bool = True


class PCSystemStats(BaseModel):
    """Read-only host telemetry snapshot returned by GET /pc/stats."""

    cpu_percent: float = Field(..., ge=0.0, le=100.0)
    ram_percent: float = Field(..., ge=0.0, le=100.0)
    disk_free_gb: float = Field(..., ge=0.0)
    top_processes: list[dict[str, Any]] = Field(default_factory=list)


class PCExecutionResult(BaseModel):
    """Uniform execution response emitted by Local PC Bridge endpoints."""

    request_id: str
    action_type: str
    status: PCExecutionStatus
    stdout: str = ""
    stderr: str = ""
    dry_run_preview: str = ""
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

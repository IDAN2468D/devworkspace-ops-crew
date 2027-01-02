"""Pydantic v2 schemas for PC & Bridge Health Watchdog alerts (MCP #59)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ProcessSummary(BaseModel):
    """Sanitized process entry — NEVER includes cmdline or environment variables."""

    model_config = ConfigDict(extra="forbid")

    pid: int = 0
    name: str = "unknown"
    memory_percent: float = 0.0


class WatchdogThresholds(BaseModel):
    """Configurable alert thresholds and anti-spam cooldown window."""

    cpu_percent: float = Field(default=90.0, ge=1.0, le=100.0)
    ram_percent: float = Field(default=88.0, ge=1.0, le=100.0)
    disk_percent: float = Field(default=92.0, ge=1.0, le=100.0)
    cooldown_seconds: int = Field(default=900, ge=10, le=86400)


class PCHealthSnapshot(BaseModel):
    """Bounded PC telemetry snapshot collected from local_pc_bridge."""

    bridge_online: bool = True
    cpu_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    ram_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    disk_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    battery_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    power_plugged: bool | None = None
    ups_status: str = "unknown"
    top_processes: list[ProcessSummary] = Field(default_factory=list, max_length=5)


class WatchdogAlert(BaseModel):
    """Structured threshold or bridge state-transition alert."""

    alert_type: str
    severity: str = "warning"
    value: float | None = None
    threshold: float | None = None
    message: str = ""
    suppressed_by_cooldown: bool = False


class WatchdogEvaluationResult(BaseModel):
    """Result of evaluating a PC health snapshot with cooldown deduplication."""

    ok: bool = True
    status_code: int = 200
    bridge_online: bool = True
    cpu_percent: float = 0.0
    ram_percent: float = 0.0
    disk_percent: float = 0.0
    top_processes: list[ProcessSummary] = Field(default_factory=list, max_length=5)
    alerts: list[WatchdogAlert] = Field(default_factory=list)
    suppressed_by_cooldown: bool = False
    event_published: bool = False
    error: str | None = None

"""Pydantic v2 schemas and safety constants for Phase 38 — Autonomous Browser-Use Agent."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

MAX_BROWSER_STEPS = 8
MAX_BROWSER_DOMAINS = 3
MAX_BROWSER_TIMEOUT_SECONDS = 30
BROWSER_APPROVAL_ACTION = "browser_use_submit_action"

BROWSER_ALLOWED_ACTIONS: tuple[str, ...] = ("navigate", "search", "extract", "compare", "submit_form", "click_mutate")
BROWSER_READ_ONLY_ACTIONS: tuple[str, ...] = ("navigate", "search", "extract", "compare")
BROWSER_WRITE_ACTIONS: tuple[str, ...] = ("submit_form", "click_mutate")

BrowserActionType = Literal["navigate", "search", "extract", "compare", "submit_form", "click_mutate"]
BrowserStatus = Literal["ok", "planned", "pending_hitl", "blocked", "error"]


def _normalize_browser_action(value: Any) -> str:
    clean = str(value or "").strip().lower()
    if clean not in BROWSER_ALLOWED_ACTIONS:
        raise ValueError(f"Unsupported browser action: {clean}")
    return clean


class BrowserStep(BaseModel):
    """Single bounded browser action step."""

    action: BrowserActionType
    url: str | None = Field(default=None, max_length=2048)
    query: str | None = Field(default=None, max_length=500)
    selector: str | None = Field(default=None, max_length=300)
    value: str | None = Field(default=None, max_length=1000)
    description: str = Field(default="", max_length=500)

    @field_validator("action", mode="before")
    @classmethod
    def _validate_action(cls, value: Any) -> str:
        return _normalize_browser_action(value)


class BrowserTaskRequest(BaseModel):
    """Bounded browser task request (<=8 steps, <=3 target URLs, <=30s timeout)."""

    run_id: str = Field(default_factory=lambda: f"br_{uuid4().hex[:12]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    goal: str = Field(default="", max_length=2000)
    query: str = Field(default="", max_length=500)
    action: BrowserActionType = "compare"
    target_urls: list[str] = Field(default_factory=list)
    steps: list[BrowserStep] = Field(default_factory=list)
    timeout_seconds: float = Field(default=float(MAX_BROWSER_TIMEOUT_SECONDS), gt=0)
    dry_run: bool = True

    @field_validator("action", mode="before")
    @classmethod
    def _validate_action(cls, value: Any) -> str:
        return _normalize_browser_action(value)

    @field_validator("target_urls")
    @classmethod
    def _validate_target_urls(cls, value: list[str]) -> list[str]:
        if len(value) > MAX_BROWSER_DOMAINS:
            raise ValueError(f"BROWSER_PLAN_LIMIT_EXCEEDED: target_urls ({len(value)}) > {MAX_BROWSER_DOMAINS}")
        return value

    @field_validator("steps")
    @classmethod
    def _validate_steps(cls, value: list[BrowserStep]) -> list[BrowserStep]:
        if len(value) > MAX_BROWSER_STEPS:
            raise ValueError(f"BROWSER_PLAN_LIMIT_EXCEEDED: steps ({len(value)}) > {MAX_BROWSER_STEPS}")
        return value

    @field_validator("timeout_seconds")
    @classmethod
    def _validate_timeout(cls, value: float) -> float:
        if value > MAX_BROWSER_TIMEOUT_SECONDS:
            raise ValueError(f"BROWSER_PLAN_LIMIT_EXCEEDED: timeout_seconds ({value}) > {MAX_BROWSER_TIMEOUT_SECONDS}")
        return value


class BrowserOfferItem(BaseModel):
    """Structured product offer returned from multi-site comparison."""

    site: str = Field(..., min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=500)
    price: float = Field(..., ge=0)
    currency: str = Field(default="ILS", min_length=1, max_length=16)
    url: str = Field(..., min_length=1, max_length=2048)
    in_stock: bool = True
    notes: str = Field(default="", max_length=500)


class BrowserTaskResult(BaseModel):
    """Envelope returned by the bounded autonomous browser executor."""

    run_id: str
    tenant_id: str = "default"
    status: BrowserStatus = "ok"
    action: str = "compare"
    query: str = ""
    offers: list[BrowserOfferItem] = Field(default_factory=list)
    summary_text: str = ""
    wrapped_dom_context: str = ""
    domains_visited: list[str] = Field(default_factory=list)
    steps_executed: int = Field(default=0, ge=0, le=MAX_BROWSER_STEPS)
    duration_ms: int = Field(default=0, ge=0)
    executed_write: bool = False
    masked_entities: list[str] = Field(default_factory=list)
    error_code: str | None = None
    blocked_reason: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BrowserSubmitActionPayload(BaseModel):
    """HITL CRITICAL payload for state-changing browser actions."""

    run_id: str = Field(default_factory=lambda: f"br_{uuid4().hex[:12]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    target_url: str = Field(..., min_length=1, max_length=2048)
    form_summary: str = Field(..., min_length=1, max_length=1000)
    role: str = Field(default="viewer", min_length=1, max_length=64)
    dry_run_preview: str = Field(default="", max_length=2000)
    allow_auto_approve: bool = False
    risk_level: Literal["CRITICAL"] = "CRITICAL"
    ttl_seconds: int = Field(default=600, ge=60, le=3600)


__all__ = [
    "BROWSER_ALLOWED_ACTIONS", "BROWSER_APPROVAL_ACTION", "BROWSER_READ_ONLY_ACTIONS",
    "BROWSER_WRITE_ACTIONS", "MAX_BROWSER_DOMAINS", "MAX_BROWSER_STEPS",
    "MAX_BROWSER_TIMEOUT_SECONDS", "BrowserActionType", "BrowserOfferItem", "BrowserStatus",
    "BrowserStep", "BrowserSubmitActionPayload", "BrowserTaskRequest", "BrowserTaskResult",
]

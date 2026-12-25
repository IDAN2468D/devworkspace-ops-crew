"""Pydantic v2 schemas and safety constants for Phase 36/37 — Desktop Computer-Use Autopilot."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

AUTOPILOT_ALLOWED_ACTIONS: tuple[str, ...] = (
    "focus_window", "click", "double_click", "right_click", "drag",
    "vision_click", "open_url", "type_text", "hotkey", "scroll", "wait",
)
AUTOPILOT_SAFE_HOTKEYS: tuple[str, ...] = (
    "ctrl+c", "ctrl+v", "ctrl+s", "ctrl+z", "ctrl+a", "ctrl+f",
    "ctrl+l", "ctrl+t", "ctrl+w", "ctrl+shift+p", "f5", "enter", "tab", "esc",
)
AUTOPILOT_DENIED_HOTKEYS: tuple[str, ...] = ("alt+f4", "win+r", "ctrl+alt+del")
AUTOPILOT_MAX_STEPS = 8
AUTOPILOT_MIN_STEPS = 1
AUTOPILOT_APPROVAL_ACTION = "pc_autopilot_execute_plan"

_KEY_ALIASES: dict[str, str] = {
    "control": "ctrl", "escape": "esc", "delete": "del",
    "windows": "win", "super": "win", "return": "enter",
}

AutopilotActionType = Literal[
    "focus_window", "click", "double_click", "right_click", "drag",
    "vision_click", "open_url", "type_text", "hotkey", "scroll", "wait",
]
AutopilotStatus = Literal[
    "planned", "pending_hitl", "dry_run", "ok", "executed", "aborted", "blocked", "error", "killed",
]


def validate_hotkey(keys: str | list[str] | tuple[str, ...]) -> str:
    """Normalize and validate a hotkey combo against deny-list and safe allowlist."""
    parts = [p.strip() for p in (keys.split("+") if isinstance(keys, str) else list(keys))]
    normalized = [_KEY_ALIASES.get(p.lower(), p.lower()) for p in parts if p]
    if not normalized:
        raise ValueError("Hotkey cannot be empty.")
    combo = "+".join(normalized)
    if combo in AUTOPILOT_DENIED_HOTKEYS:
        raise ValueError(f"Unsafe hotkey denied: {combo}")
    if combo not in AUTOPILOT_SAFE_HOTKEYS:
        raise ValueError(f"Hotkey not in safe allowlist: {combo}")
    return combo


class AutopilotStep(BaseModel):
    """Single bounded desktop automation step validated before planning or execution."""

    step_index: int = Field(default=1, ge=AUTOPILOT_MIN_STEPS, le=AUTOPILOT_MAX_STEPS)
    action: AutopilotActionType
    target_window: str | None = Field(default=None, max_length=256)
    x: int | None = Field(default=None, ge=0, le=7680)
    y: int | None = Field(default=None, ge=0, le=4320)
    end_x: int | None = Field(default=None, ge=0, le=7680)
    end_y: int | None = Field(default=None, ge=0, le=4320)
    url: str | None = Field(default=None, max_length=2048)
    target_description: str | None = Field(default=None, max_length=500)
    text: str | None = Field(default=None, max_length=1000)
    keys: list[str] | str | None = None
    scroll_amount: int | None = Field(default=None, ge=-2000, le=2000)
    wait_ms: int | None = Field(default=None, ge=0, le=10000)
    description: str = Field(default="", max_length=500)

    @field_validator("action", mode="before")
    @classmethod
    def _validate_action(cls, value: Any) -> str:
        clean = str(value or "").strip().lower()
        if clean not in AUTOPILOT_ALLOWED_ACTIONS:
            raise ValueError(f"Unsupported autopilot action: {clean}")
        return clean

    @model_validator(mode="after")
    def _validate_step(self) -> AutopilotStep:
        if self.action == "hotkey":
            if not self.keys:
                raise ValueError("hotkey action requires non-empty keys.")
            validate_hotkey(self.keys)
        elif self.action == "open_url":
            raw_url = (self.url or "").strip()
            if not raw_url or any(ord(c) < 32 for c in raw_url) or not raw_url.lower().startswith("https://"):
                raise ValueError("UNSAFE_URL: open_url requires a non-empty https:// URL.")
            self.url = raw_url
        elif self.action == "vision_click":
            if not (self.target_description or "").strip():
                raise ValueError("vision_click action requires non-empty target_description.")
        elif self.action == "drag" and any(v is None for v in (self.x, self.y, self.end_x, self.end_y)):
            raise ValueError("drag action requires x, y, end_x, and end_y.")
        return self


class AutopilotPlan(BaseModel):
    """Bounded dry-run desktop plan produced by the Vision-to-Action planner."""

    plan_id: str = Field(default_factory=lambda: f"ap_{uuid4().hex[:12]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    goal: str = Field(..., min_length=1, max_length=2000)
    window_title: str = Field(default="", max_length=256)
    steps: list[AutopilotStep] = Field(..., min_length=AUTOPILOT_MIN_STEPS, max_length=AUTOPILOT_MAX_STEPS)
    screen_context_wrapped: str = ""
    dry_run: bool = True
    hitl_required: bool = True
    executed: bool = False
    allow_auto_approve: bool = False
    approval_action: str = AUTOPILOT_APPROVAL_ACTION
    risk_level: Literal["CRITICAL"] = "CRITICAL"
    ttl_seconds: int = Field(default=600, ge=60, le=3600)
    max_retries_per_step: int = Field(default=1, ge=0, le=1)
    masked_entities: list[str] = Field(default_factory=list)
    status: AutopilotStatus = "planned"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AutopilotRunRequest(BaseModel):
    """Execution request sent to POST /pc/autopilot/run-plan (dry_run=True by default)."""

    plan_id: str = Field(default_factory=lambda: f"ap_{uuid4().hex[:12]}")
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    steps: list[AutopilotStep] = Field(..., min_length=AUTOPILOT_MIN_STEPS, max_length=AUTOPILOT_MAX_STEPS)
    target_window: str | None = Field(default=None, max_length=256)
    dry_run: bool = True
    hitl_approval_id: str | None = None
    ledger_signature: str | None = None
    verify_screenshot: bool = True
    max_width: int = Field(default=1280, ge=64, le=1920)
    max_height: int = Field(default=720, ge=64, le=1080)
    max_retries_per_step: int = Field(default=1, ge=0, le=1)
    timeout_seconds: float = Field(default=30.0, ge=1.0, le=30.0)


class AutopilotRunResult(BaseModel):
    """Result envelope returned by POST /pc/autopilot/run-plan."""

    run_id: str = Field(default_factory=lambda: f"aprun_{uuid4().hex[:12]}")
    plan_id: str
    tenant_id: str = "default"
    status: AutopilotStatus = "dry_run"
    mode: Literal["dry_run", "live"] = "dry_run"
    executed: bool = False
    steps_total: int = Field(default=0, ge=0, le=AUTOPILOT_MAX_STEPS)
    steps_completed: int = Field(default=0, ge=0, le=AUTOPILOT_MAX_STEPS)
    step_results: list[dict[str, Any]] = Field(default_factory=list)
    aborted_step: int | None = None
    blocked_reason: str | None = None
    verification_screenshot_b64: str | None = None
    ledger_signature: str | None = None
    finished_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


__all__ = [
    "AUTOPILOT_ALLOWED_ACTIONS", "AUTOPILOT_APPROVAL_ACTION", "AUTOPILOT_DENIED_HOTKEYS",
    "AUTOPILOT_MAX_STEPS", "AUTOPILOT_MIN_STEPS", "AUTOPILOT_SAFE_HOTKEYS",
    "AutopilotActionType", "AutopilotPlan", "AutopilotRunRequest", "AutopilotRunResult",
    "AutopilotStatus", "AutopilotStep", "validate_hotkey",
]

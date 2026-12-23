"""Pydantic v2 schemas for HITL-governed PC Live Vision Debugger (MCP #58)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class VisionDebugRequest(BaseModel):
    """Request to inspect and diagnose the active PC screen via Gemini Vision."""

    prompt: str = Field(default="Explain the error on screen", max_length=1000)
    window_title: str = Field(default="", max_length=256)
    copy_fix_to_clipboard: bool = False
    dry_run: bool = True
    hitl_approved: bool = False
    tenant_id: str = "default"


class VisionDebugDiagnosis(BaseModel):
    """Secret-redacted vision diagnosis result (never carries image bytes in Kafka)."""

    ok: bool = True
    status: str = "dry_run"
    status_code: int = 200
    window_title: str = ""
    summary: str = ""
    root_cause: str = ""
    suggested_fix: str = ""
    copied_to_clipboard: bool = False
    hitl_required: bool = False
    secrets_redacted: bool = True
    event_published: bool = False
    error: str | None = None
    detail: str = ""

    def to_audit_metadata(self) -> dict[str, object]:
        """Return metadata-only Kafka payload (strictly NO screenshot bytes)."""
        return {
            "status": self.status,
            "window_title": self.window_title[:120],
            "has_fix": bool(self.suggested_fix),
            "copied_to_clipboard": self.copied_to_clipboard,
            "secrets_redacted": self.secrets_redacted,
            "error": self.error,
        }

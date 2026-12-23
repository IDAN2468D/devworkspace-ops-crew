"""Pydantic v2 schemas for Zero-Trust Smart File Drop Relay (MCP #57)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AllowedExtension = Literal[".pdf", ".png", ".jpg", ".jpeg", ".txt", ".md", ".csv", ".json"]
FileRelayDirection = Literal["push", "pull", "list"]

ALLOWED_DROP_EXTENSIONS: frozenset[str] = frozenset(
    {".pdf", ".png", ".jpg", ".jpeg", ".txt", ".md", ".csv", ".json"}
)
BLOCKED_DROP_EXTENSIONS: frozenset[str] = frozenset(
    {".exe", ".ps1", ".bat", ".sh", ".dll", ".cmd", ".msi", ".vbs", ".scr", ".com"}
)
MAX_DROP_BYTES: int = 15 * 1024 * 1024  # 15 MB


class FileDropEntry(BaseModel):
    """Metadata-only entry representing a file in the allowlisted drop folder."""

    filename: str
    extension: str = ""
    byte_size: int = 0
    sha256_prefix: str = ""


class FileDropRequest(BaseModel):
    """Request to save or relay a file into the allowlisted Windows drop directory."""

    filename: str = Field(..., min_length=1, max_length=255)
    content_base64: str = ""
    index_in_rag: bool = False
    dry_run: bool = True
    direction: FileRelayDirection = "push"
    hitl_approved: bool = False


class FileDropResult(BaseModel):
    """Zero-Trust result and metadata-only audit summary for file drop relay."""

    ok: bool = True
    action: FileRelayDirection = "list"
    status: str = "ok"
    status_code: int = 200
    filename: str = ""
    extension: str = ""
    byte_size: int = 0
    sha256_prefix: str = ""
    direction: FileRelayDirection = "list"
    indexed: bool = False
    hitl_required: bool = False
    files: list[FileDropEntry] = Field(default_factory=list)
    content_base64: str | None = None
    event_published: bool = False
    error: str | None = None
    detail: str = ""

    def to_audit_metadata(self) -> dict[str, object]:
        """Return metadata-only Kafka payload (strictly NO raw file bytes)."""
        return {
            "filename": self.filename,
            "extension": self.extension,
            "byte_size": self.byte_size,
            "sha256_prefix": self.sha256_prefix,
            "direction": self.direction,
            "indexed": self.indexed,
        }

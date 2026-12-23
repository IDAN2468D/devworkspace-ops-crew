"""Loopback-only HMAC-protected FastAPI router for /pc/clipboard."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from services.local_pc_bridge.clipboard_executors import (
    get_clipboard_text,
    set_clipboard_text,
)
from shared.schemas_clipboard import ClipboardRequest, ClipboardResult

router = APIRouter(prefix="/pc", tags=["clipboard"])


@router.get("/clipboard", response_model=ClipboardResult)
def pc_clipboard_get() -> ClipboardResult:
    """Read the volatile clipboard buffer (masked, secret-blocked)."""
    return get_clipboard_text(source_device="pc", target_device="telegram")


@router.post("/clipboard", response_model=ClipboardResult)
def pc_clipboard_set(req: ClipboardRequest) -> ClipboardResult:
    """Validate and update the volatile clipboard buffer (secret-blocked)."""
    res = set_clipboard_text(
        req.text,
        dry_run=req.dry_run,
        ttl_seconds=req.ttl_seconds,
        source_device=req.source_device,
        target_device=req.target_device,
    )
    if not res.ok and res.error in ("secret_detected", "text_too_large"):
        raise HTTPException(status_code=403 if res.error == "secret_detected" else 413, detail=res.detail)
    return res

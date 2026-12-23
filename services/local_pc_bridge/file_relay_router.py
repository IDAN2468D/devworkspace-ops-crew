"""Loopback-only HMAC-protected FastAPI router for /pc/files/drop."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from services.local_pc_bridge.file_relay_executors import (
    list_drop_files,
    read_drop_file,
    save_drop_file,
)
from shared.schemas_file_relay import FileDropRequest, FileDropResult

router = APIRouter(prefix="/pc/files", tags=["file-drop-relay"])


@router.get("/drop", response_model=FileDropResult)
def pc_drop_list(limit: int = Query(default=50, ge=1, le=200)) -> FileDropResult:
    """List files in the allowlisted DevWorkspace drop folder."""
    return list_drop_files(limit=limit)


@router.post("/drop", response_model=FileDropResult)
def pc_drop_save(req: FileDropRequest) -> FileDropResult:
    """Validate and save a file into the allowlisted drop folder."""
    res = save_drop_file(
        req.filename,
        req.content_base64,
        index_in_rag=req.index_in_rag,
        dry_run=req.dry_run,
    )
    if not res.ok:
        raise HTTPException(status_code=res.status_code, detail=res.error or res.detail)
    return res


@router.get("/drop/{filename}", response_model=FileDropResult)
def pc_drop_pull(
    filename: str,
    dry_run: bool = Query(default=True),
    hitl_approved: bool = Query(default=False),
) -> FileDropResult:
    """Pull a validated file from the drop folder (HITL required for live pulls)."""
    res = read_drop_file(filename, dry_run=dry_run, hitl_approved=hitl_approved)
    if not res.ok:
        raise HTTPException(status_code=res.status_code, detail=res.error or res.detail)
    return res

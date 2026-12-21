"""Phase 21 HITL v2 action handler & dry-run preview for governed memory fact purge."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from shared.schemas_phase21 import MemoryForgetRequest

logger = logging.getLogger(__name__)

EXECUTED_PHASE21_ACTIONS: list[dict[str, Any]] = []


def _validate_fact_id(fact_id: str) -> str:
    clean = (fact_id or "").strip()
    if not clean or len(clean) > 128 or ".." in clean or any(ch in clean for ch in ("/", "\\", "?", "#")) or any(ord(ch) < 32 for ch in clean):
        raise HTTPException(status_code=400, detail="Invalid or missing memory fact_id.")
    return clean


def _call_live_memory_forget(fact_id: str, request: MemoryForgetRequest) -> dict[str, Any] | None:
    """Invoke memory_consolidation_service DELETE endpoint when MEMORY_CONSOLIDATION_ENABLED=true."""
    enabled = os.getenv("MEMORY_CONSOLIDATION_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    base_url = os.getenv("MEMORY_CONSOLIDATION_SERVICE_URL", "").strip()
    if not enabled or not base_url:
        return None
    timeout = float(os.getenv("MEMORY_CONSOLIDATION_TIMEOUT_SECONDS", "15.0"))
    url = f"{base_url.rstrip('/')}/api/v1/memory/facts/{quote(fact_id, safe='')}"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request("DELETE", url, json=request.model_dump(mode="json"), headers={"X-Tenant-ID": request.tenant_id})
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("memory_consolidation_service returned %s: %s", exc.response.status_code, exc.response.text[:300])
        raise HTTPException(status_code=exc.response.status_code, detail="Memory fact purge failed.") from exc
    except Exception as exc:
        logger.warning("memory_consolidation_service unreachable: %s", exc)
        raise HTTPException(status_code=502, detail="Memory consolidation service unreachable.") from exc


def build_phase21_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a transparent dry-run preview before HITL approval of memory fact purge."""
    fact_id = str(payload.get("fact_id") or "").strip()
    tenant_id = str(payload.get("tenant_id") or "default").strip() or "default"
    reason = str(payload.get("reason") or "user_requested_forget")
    return {
        "kind": "phase21_memory",
        "action_type": action_type,
        "fact_id": fact_id,
        "tenant_id": tenant_id,
        "reason": reason,
        "summary_line": f"[Memory Forget] Purge fact='{fact_id or 'unknown'}' (tenant='{tenant_id}', MEDIUM HITL)",
    }


def execute_memory_forget_fact(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute MEDIUM-risk governed purge of a consolidated memory fact (offline dry-run fallback)."""
    fact_id = _validate_fact_id(str(payload.get("fact_id") or ""))
    try:
        req = MemoryForgetRequest(
            tenant_id=str(payload.get("tenant_id") or "default").strip() or "default",
            reason=str(payload.get("reason") or "user_requested_forget").strip(),
            requested_by=str(payload.get("requested_by") or "user").strip(),
            hitl_approval_id=str(payload["hitl_approval_id"]).strip() if payload.get("hitl_approval_id") else None,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid memory forget payload: {exc.errors()[:2]}") from exc

    live = _call_live_memory_forget(fact_id, req)
    ref_id = f"p21_{uuid4().hex[:10]}"
    entry: dict[str, Any] = {
        "mode": "live" if live is not None else "dry_run",
        "action_type": "memory_forget_fact",
        "execution_ref": ref_id,
        "target": fact_id,
        "fact_id": fact_id,
        "tenant_id": req.tenant_id,
        "reason": req.reason,
        "requested_by": req.requested_by,
        "hitl_approval_id": req.hitl_approval_id,
        "risk_level": "MEDIUM",
        "executed": live is not None,
        "executed_at": datetime.now(UTC).isoformat(),
        "rollback_payload": {
            "reversible": False,
            "execution_ref": ref_id,
            "fact_id": fact_id,
            "note": "Purging consolidated memory emits memory.purged and requires human approval.",
        },
    }
    if live is not None:
        entry["purge_result"] = live
    EXECUTED_PHASE21_ACTIONS.append(entry)
    return entry


PHASE21_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "memory_forget_fact": execute_memory_forget_fact,
}

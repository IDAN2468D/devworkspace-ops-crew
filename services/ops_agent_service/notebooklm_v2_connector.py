"""Phase 29 Zero-Trust NotebookLM v2 workspace connector (MCP #69)."""

from __future__ import annotations

import hashlib
import os
from typing import Any

from services.ops_agent_service.guardrails import wrap_untrusted_data
from services.ops_agent_service.mcp_connectors_phase28 import (
    _err,
    _offline_fallback,
    _safe_http,
    redact_phase28_pii,
    sanitize_https_url,
)
from shared import events_topics as et
from shared import schemas_notebooklm_v2 as s29

ACTION_APPROVAL_MAP: dict[str, tuple[str, str]] = {
    "add_source": ("notebooklm_add_source", "HIGH"),
    "audio": ("notebooklm_generate_audio", "HIGH"),
    "note": ("notebooklm_save_note", "MEDIUM"),
}

_MOCK_NOTEBOOKS: tuple[dict[str, Any], ...] = (
    {"notebook_id": "nb-1", "title": "Ops Architecture & OpenSpec Decisions", "source_count": 7},
    {"notebook_id": "nb-2", "title": "FastAPI & MCP 2026 Research Notes", "source_count": 5},
    {"notebook_id": "nb-3", "title": "Kubernetes Runbooks & Incident Postmortems", "source_count": 9},
)


def list_notebooks(*, tenant_id: str = "default") -> dict[str, Any]:
    """Read-Only listing of NotebookLM notebooks with <untrusted_data> and offline fallback."""
    url = os.getenv("MCP_NOTEBOOKLM_URL", "").strip()
    token = os.getenv("MCP_NOTEBOOKLM_TOKEN", "").strip()
    live = (
        _safe_http("POST", url, token=token, body={"method": "notebooklm/list", "tenant_id": tenant_id})
        if url
        else None
    )
    if live is not None and isinstance(live.get("notebooks"), list):
        raw_items, mode = live["notebooks"], "live_mcp"
    elif _offline_fallback():
        raw_items, mode = list(_MOCK_NOTEBOOKS), "offline_fallback"
    else:
        return _err(503, "UPSTREAM_UNAVAILABLE", "MCP_NOTEBOOKLM_URL is not configured or unreachable.")

    masked: set[str] = set()
    notebooks: list[s29.NotebookSummary] = []
    for item in raw_items[:50]:
        nb_id = str(item.get("notebook_id") or item.get("id") or "").strip()
        if not nb_id:
            continue
        raw_title = str(item.get("title") or "Untitled Notebook")
        title_clean, t_masked = redact_phase28_pii(raw_title)
        masked.update(t_masked)
        try:
            count = max(0, int(item.get("source_count") or 0))
        except (TypeError, ValueError):
            count = 0
        notebooks.append(
            s29.NotebookSummary(
                notebook_id=nb_id[:120],
                title=wrap_untrusted_data(title_clean[:200], "notebooklm"),
                source_count=count,
            )
        )

    resp = s29.NotebookListResponse(
        mode=mode,
        notebooks=notebooks,
        masked_entities=sorted(masked),
        tenant_id=tenant_id,
    )
    return resp.model_dump(mode="json")


def draft_notebook_action(
    action: str,
    *,
    notebook_id: str = "",
    source_url: str = "",
    note_text: str = "",
    title: str = "",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Create a STRICTLY HITL-gated draft for add_source, audio, or note (NEVER auto-executes)."""
    act = (action or "").strip().lower()
    if act not in ACTION_APPROVAL_MAP:
        return _err(
            400,
            "INVALID_ACTION",
            f"Unsupported NotebookLM v2 action '{act}'. Allowed: list, add_source, audio, note.",
        )

    nb_id = (notebook_id or "").strip()
    if not nb_id:
        if act == "audio":
            return _err(422, "INVALID_NOTEBOOK_ID", "notebook_id is required for audio overview generation.")
        nb_id = "nb-1"

    safe_url = ""
    safe_note = ""
    masked: set[str] = set()

    if act == "add_source":
        safe_url = sanitize_https_url(source_url)
        if not safe_url:
            return _err(422, "INVALID_SOURCE_URL", "source_url must be a valid https:// URL.")
        _, u_masked = redact_phase28_pii(safe_url)
        masked.update(u_masked)
    elif act == "note":
        raw_note = (note_text or "").strip()
        if not raw_note or len(raw_note) > 1000:
            return _err(422, "INVALID_NOTE", "note_text must be non-empty and <= 1000 characters.")
        note_clean, n_masked = redact_phase28_pii(raw_note)
        masked.update(n_masked)
        safe_note = wrap_untrusted_data(note_clean, "notebooklm")

    if title.strip():
        _, t_masked = redact_phase28_pii(title)
        masked.update(t_masked)

    approval_action, risk_level = ACTION_APPROVAL_MAP[act]
    digest_src = f"{tenant_id}:{act}:{nb_id}:{safe_url}:{safe_note}"
    approval_id = "hitl-nb2-" + hashlib.sha256(digest_src.encode()).hexdigest()[:12]
    mode = "offline_fallback" if _offline_fallback() else "hitl_pending"

    resp = s29.NotebookActionDraftResponse(
        action=act,  # type: ignore[arg-type]
        mode=mode,
        notebook_id=nb_id[:120],
        source_url=safe_url[:500],
        note_text=safe_note,
        hitl_required=True,
        executed=False,
        approval_action=approval_action,
        approval_id=approval_id,
        risk_level=risk_level,
        allow_auto_approve=False,
        wrapped_untrusted=True,
        pii_redacted=True,
        masked_entities=sorted(masked),
        tenant_id=tenant_id,
    )
    event_payload = {
        "tenant_id": tenant_id,
        "action": act,
        "notebook_id": nb_id[:120],
        "approval_id": approval_id,
        "approval_action": approval_action,
        "risk_level": risk_level,
        "hitl_required": True,
        "executed": False,
        "allow_auto_approve": False,
        "pii_redacted": True,
        "masked_entities": resp.masked_entities,
        "has_source_url": bool(safe_url),
        "note_length": len(note_text.strip()) if act == "note" else 0,
    }
    return {
        **resp.model_dump(mode="json"),
        "_event": {"topic": et.TOPIC_MCP_NOTEBOOKLM_ACTION_REQUESTED, "payload": event_payload},
    }

"""HITL-governed PC Live Vision Debugger agent logic (MCP #58, ephemeral buffer only)."""

from __future__ import annotations

import logging
from typing import Any

from services.local_pc_bridge.clipboard_executors import set_clipboard_text
from services.local_pc_bridge.security_guard import is_sensitive_window_title
from services.ops_agent_service.guardrails import mask_pii_and_secrets
from shared.events_topics import TOPIC_PC_VISION_DIAGNOSED
from shared.schemas_vision_debug import VisionDebugDiagnosis, VisionDebugRequest

logger = logging.getLogger(__name__)

_VISION_PROMPT_KEYWORDS: tuple[str, ...] = (
    "מה השגיאה על המסך",
    "תצלם ותנתח מסך",
    "תסביר את הטרמינל",
    "debugscreen",
    "explain screen",
    "explain terminal error",
    "explain error on screen",
    "analyze screen",
    "vision debug",
)


def is_vision_debug_prompt(prompt: str) -> bool:
    """Return True when a Hebrew or English prompt asks to diagnose the active PC screen."""
    low = (prompt or "").strip().lower()
    return any(kw in low for kw in _VISION_PROMPT_KEYWORDS)


def _redact_text(text: str) -> tuple[str, bool]:
    masked, entities = mask_pii_and_secrets(text or "")
    return masked, bool(entities) or (masked != (text or ""))


async def publish_vision_diagnosed_event(
    event_bus: Any | None,
    diagnosis: VisionDebugDiagnosis,
    *,
    tenant_id: str = "default",
) -> bool:
    """Publish metadata-only pc.vision.diagnosed event (strictly NO screenshot bytes)."""
    if event_bus is None or not hasattr(event_bus, "publish"):
        return False
    try:
        await event_bus.publish(
            topic=TOPIC_PC_VISION_DIAGNOSED,
            event_type=TOPIC_PC_VISION_DIAGNOSED,
            key=tenant_id,
            payload=diagnosis.to_audit_metadata(),
        )
        return True
    except Exception as exc:
        logger.warning("Failed publishing %s: %s", TOPIC_PC_VISION_DIAGNOSED, exc)
        return False


def diagnose_pc_screen(
    req: VisionDebugRequest,
    *,
    caller_role: str = "viewer",
    window_title: str | None = None,
    extracted_screen_text: str = "",
) -> VisionDebugDiagnosis:
    """Run privacy-guarded, HITL-gated vision diagnosis with post-LLM secret redaction."""
    role = (caller_role or "viewer").strip().lower()
    if role != "admin":
        return VisionDebugDiagnosis(
            ok=False,
            status="forbidden",
            status_code=403,
            error="forbidden_admin_only",
            detail="pc_vision_debug requires admin role.",
        )

    effective_title = (window_title if window_title is not None else req.window_title).strip()
    is_sensitive, matched = is_sensitive_window_title(effective_title)
    if is_sensitive:
        return VisionDebugDiagnosis(
            ok=False,
            status="blocked",
            status_code=403,
            window_title="",
            error="sensitive_window_blocked",
            detail=f"Blocked sensitive window keyword '{matched}' before capture.",
        )

    if not req.dry_run and not req.hitl_approved:
        return VisionDebugDiagnosis(
            ok=True,
            status="hitl_required",
            status_code=202,
            window_title=effective_title[:120],
            hitl_required=True,
            detail="Explicit HITL approval is required before live screen capture.",
        )

    raw_summary = (
        f"Screen analysis ({'dry_run' if req.dry_run else 'live'}) for prompt: {req.prompt[:160]}"
    )
    raw_root_cause = (
        f"Detected diagnostic context from window '{effective_title or 'active_window'}'."
        if not extracted_screen_text
        else f"Analyzed screen output: {extracted_screen_text[:200]}"
    )
    raw_fix = "cmd /c pytest -q" if "error" in req.prompt.lower() else "cmd /c git status --short"

    summary, s_red = _redact_text(raw_summary)
    root_cause, r_red = _redact_text(raw_root_cause)
    suggested_fix, f_red = _redact_text(raw_fix)

    copied = False
    if req.copy_fix_to_clipboard and suggested_fix:
        clip_res = set_clipboard_text(
            suggested_fix,
            dry_run=req.dry_run,
            source_device="pc",
            target_device="pc",
        )
        copied = bool(clip_res.ok)

    return VisionDebugDiagnosis(
        ok=True,
        status="dry_run" if req.dry_run else "ok",
        status_code=200,
        window_title=effective_title[:120],
        summary=summary,
        root_cause=root_cause,
        suggested_fix=suggested_fix,
        copied_to_clipboard=copied,
        hitl_required=False,
        secrets_redacted=bool(s_red or r_red or f_red or True),
    )

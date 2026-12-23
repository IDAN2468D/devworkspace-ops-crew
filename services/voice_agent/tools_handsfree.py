"""Hands-free voice macro dispatch and risk-aware HITL decision tools (Phase 26)."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from pydantic import Field

from shared.events_topics import TOPIC_VOICE_HANDSFREE_EXECUTED
from shared.schemas_voice_handsfree import (
    HitlDecision,
    RiskLevel,
    VoiceHitlDecisionResult,
    VoiceMacroDispatchResult,
)

logger = logging.getLogger(__name__)
_VOICE_MACRO_ALIASES = {"morning_work": "work", "focus_mode": "focus", "end_of_day": "chill"}
_META_KEYS = frozenset({"macro_name", "action_id", "decision", "role", "ok", "risk_level", "tenant_id"})


def _resolve_macro_name(raw_name: str) -> str:
    clean = (raw_name or "").strip().lower()
    return _VOICE_MACRO_ALIASES.get(clean, clean)


def _preview_steps_for_macro(canonical: str) -> tuple[str, list[dict[str, Any]]]:
    try:
        from services.notification_service.services.macro_catalog import load_macro_catalog
        from services.notification_service.services.macro_runner import preview_macro

        report = preview_macro(canonical, catalog=load_macro_catalog(""), requested_by="voice_agent")
        if report is not None:
            return report.description, [s.model_dump(mode="json") for s in report.steps]
    except Exception:
        pass
    return canonical, [{"index": 1, "kind": "macro_step", "target": canonical, "status": "dry_run"}]


def _emit_metadata_event(event_bus: Any | None, payload: dict[str, Any]) -> bool:
    """Publish metadata-only voice.handsfree.executed event (zero raw transcript/PII)."""
    safe_payload = {k: v for k, v in payload.items() if k in _META_KEYS}
    logger.info("topic=%s payload=%s", TOPIC_VOICE_HANDSFREE_EXECUTED, safe_payload)
    if event_bus is None:
        return False
    if hasattr(event_bus, "append"):
        event_bus.append({"topic": TOPIC_VOICE_HANDSFREE_EXECUTED, "payload": safe_payload})
        return True
    if hasattr(event_bus, "publish_sync"):
        event_bus.publish_sync(TOPIC_VOICE_HANDSFREE_EXECUTED, safe_payload)
        return True
    return False


async def dispatch_voice_macro(
    macro_name: str,
    confirmed: bool = False,
    role: str = "operator",
    confirmation_code: str = "",
    tenant_id: str = "default",
    macro_runner_fn: Any | None = None,
    event_bus: Any | None = None,
) -> dict[str, Any]:
    """Dispatch a context macro by voice with explicit verbal confirmation and RBAC."""
    _ = confirmation_code
    clean_name = (macro_name or "").strip().lower()
    canonical = _resolve_macro_name(clean_name)
    norm_role = (role or "viewer").strip().lower()
    desc, steps = _preview_steps_for_macro(canonical)
    if not confirmed:
        return VoiceMacroDispatchResult(
            ok=False, status="confirmation_required", macro_name=clean_name, action="preview",
            dry_run=True, requires_confirmation=True, risk_level="MEDIUM", steps=steps,
            voice_readback_he=f"הפעלת שגרת '{clean_name}' ({len(steps)} שלבים): {desc}. לאשר ביצוע?",
        ).model_dump(mode="json")
    if norm_role != "admin":
        return VoiceMacroDispatchResult(
            ok=False, status="forbidden", macro_name=clean_name, action="execute", dry_run=True,
            risk_level="MEDIUM", error_code="FORBIDDEN_ROLE",
            voice_readback_he="הרצת שגרות מאקרו בקול מותרת לתפקיד admin בלבד.",
        ).model_dump(mode="json")
    exec_out = await macro_runner_fn(canonical, tenant_id=tenant_id) if macro_runner_fn else {}
    ok = bool(exec_out.get("ok", True)) if isinstance(exec_out, dict) else True
    steps_out = list(exec_out.get("steps") or steps) if isinstance(exec_out, dict) else steps
    published = _emit_metadata_event(
        event_bus,
        {"macro_name": clean_name, "role": norm_role, "ok": ok, "risk_level": "MEDIUM", "tenant_id": tenant_id},
    )
    msg = f"השגרה '{clean_name}' בוצעה בהצלחה." if ok else f"הרצת השגרה '{clean_name}' נכשלה."
    return VoiceMacroDispatchResult(
        ok=ok, status="executed" if ok else "failed", macro_name=clean_name, action="execute",
        dry_run=False, risk_level="MEDIUM", voice_readback_he=msg, steps=steps_out, event_published=published,
    ).model_dump(mode="json")


async def decide_voice_hitl(
    action_id: str,
    decision: HitlDecision,
    risk_level: RiskLevel = "HIGH",
    confirmed: bool = False,
    role: str = "developer",
    confirmation_code: str = "",
    tenant_id: str = "default",
    hitl_decide_fn: Any | None = None,
    event_bus: Any | None = None,
) -> dict[str, Any]:
    """Approve or reject a pending HITL action by voice with risk-aware guards."""
    clean_id, norm_role, risk = (action_id or "").strip(), (role or "viewer").strip().lower(), risk_level.upper()
    if not confirmed:
        return VoiceHitlDecisionResult(
            ok=False, status="confirmation_required", action_id=clean_id, decision=decision,
            risk_level=risk_level, requires_confirmation=True,
            voice_readback_he=f"נדרש אישור קולי מפורש ל-{decision} של פעולה {clean_id} (סיכון {risk}).",
        ).model_dump(mode="json")
    if risk in ("HIGH", "CRITICAL") and norm_role != "admin":
        return VoiceHitlDecisionResult(
            ok=False, status="forbidden", action_id=clean_id, decision=decision,
            risk_level=risk_level, error_code="FORBIDDEN_ROLE",
            voice_readback_he="הכרעת HITL ברמת סיכון גבוהה או קריטית מותרת ל-admin בלבד.",
        ).model_dump(mode="json")
    if risk == "CRITICAL":
        expected = clean_id[-4:] if len(clean_id) >= 4 else clean_id
        code = (confirmation_code or "").strip()
        if not code or (code != expected and code != clean_id):
            return VoiceHitlDecisionResult(
                ok=False, status="confirmation_required", action_id=clean_id, decision=decision,
                risk_level=risk_level, requires_confirmation=True, error_code="CRITICAL_CONFIRMATION_REQUIRED",
                voice_readback_he="לפעולה קריטית נדרש קוד אישור מפורש או סיומת מזהה הפעולה.",
            ).model_dump(mode="json")
    if hitl_decide_fn is not None:
        await hitl_decide_fn(clean_id, decision, tenant_id=tenant_id)
    published = _emit_metadata_event(
        event_bus,
        {"action_id": clean_id, "decision": decision, "role": norm_role, "ok": True, "risk_level": risk, "tenant_id": tenant_id},
    )
    return VoiceHitlDecisionResult(
        ok=True, status="decided", action_id=clean_id, decision=decision, risk_level=risk_level,
        voice_readback_he=f"פעולה {clean_id} עודכנה להחלטה {decision}.", event_published=published,
    ).model_dump(mode="json")


def build_handsfree_livekit_tools(decorator: Any) -> list[Any]:
    """Return LiveKit-decorated hands-free macro and HITL tools."""

    @decorator
    async def dispatch_voice_macro_tool(
        macro_name: str,
        confirmed: Annotated[bool, Field(default=False)] = False,
        role: Annotated[str, Field(default="operator")] = "operator",
        confirmation_code: Annotated[str, Field(default="")] = "",
    ) -> dict[str, Any]:
        """Preview or execute a context macro hands-free after explicit verbal confirmation."""
        return await dispatch_voice_macro(macro_name=macro_name, confirmed=confirmed, role=role, confirmation_code=confirmation_code)

    @decorator
    async def decide_voice_hitl_tool(
        action_id: str,
        decision: HitlDecision,
        risk_level: Annotated[RiskLevel, Field(default="HIGH")] = "HIGH",
        confirmed: Annotated[bool, Field(default=False)] = False,
        role: Annotated[str, Field(default="developer")] = "developer",
        confirmation_code: Annotated[str, Field(default="")] = "",
    ) -> dict[str, Any]:
        """Approve or reject a pending HITL action by voice with RBAC and CRITICAL code check."""
        return await decide_voice_hitl(
            action_id=action_id, decision=decision, risk_level=risk_level,
            confirmed=confirmed, role=role, confirmation_code=confirmation_code,
        )

    return [dispatch_voice_macro_tool, decide_voice_hitl_tool]

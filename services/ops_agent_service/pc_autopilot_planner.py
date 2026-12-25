"""Phase 36: Bounded Vision-to-Action Desktop Autopilot planner (dry-run, PII-redacted)."""

from __future__ import annotations

import re
import threading
from uuid import uuid4

from services.local_pc_bridge.gui_guard import check_hard_deny_window, redact_screen_pii
from services.ops_agent_service.guardrails import mask_pii_and_secrets, wrap_untrusted_data
from shared.schemas_phase35_vehicle import mask_israeli_id
from shared.schemas_phase36_autopilot import (
    AUTOPILOT_APPROVAL_ACTION,
    AUTOPILOT_MAX_STEPS,
    AUTOPILOT_MIN_STEPS,
    AutopilotPlan,
    AutopilotStep,
    validate_hotkey,
)

_DENIED_HOTKEY_RE = re.compile(r"\b(?:alt\s*\+\s*f4|win(?:dows)?\s*\+\s*r|super\s*\+\s*r|ctrl\s*\+\s*alt\s*\+\s*del(?:ete)?)\b", re.I)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IL_PHONE_RE = re.compile(r"\b(?:\+972[- ]?|0)[2-9]\d?[- ]?\d{7}\b")
_QUOTED_RE = re.compile(r"""["'“]([^"'”]{1,240})["'”]""")
_WRITE_RE = re.compile(r"(?:write|type|enter|כתוב|הקלד|לכתוב)\s+(?:text\s+)?(.{1,240})", re.I)
_APP_HINTS: tuple[tuple[str, str], ...] = (
    ("notepad", "Notepad"), ("פנקס", "Notepad"), ("vscode", "Visual Studio Code"), ("vs code", "Visual Studio Code"),
    ("cursor", "Cursor"), ("chrome", "Google Chrome"), ("edge", "Microsoft Edge"), ("explorer", "File Explorer"),
    ("calculator", "Calculator"), ("מחשבון", "Calculator"),
)
_HOTKEY_RULES: tuple[tuple[tuple[str, ...], list[str], str], ...] = (
    (("select all", "בחר הכל"), ["ctrl", "a"], "Select all"), (("copy", "העתק"), ["ctrl", "c"], "Copy selection"),
    (("paste", "הדבק"), ["ctrl", "v"], "Paste clipboard"), (("undo", "בטל"), ["ctrl", "z"], "Undo last action"),
    (("find", "search", "חפש"), ["ctrl", "f"], "Open find dialog"), (("save", "שמור"), ["ctrl", "s"], "Save document"),
    (("escape", "press esc", "סגור תפריט"), ["esc"], "Dismiss dialog"), (("press enter", "אנטר"), ["enter"], "Confirm Enter"),
)

_PLAN_LOCK = threading.Lock()
_PLAN_STORE: dict[str, AutopilotPlan] = {}


def _redact_all(text: str) -> tuple[str, list[str]]:
    """Redact API keys, tokens, cards, Israeli IDs, phones, and emails."""
    masked, entities = redact_screen_pii(text or "")
    masked, extra = mask_pii_and_secrets(masked)
    entities = list(dict.fromkeys([*entities, *extra]))
    for label, fn_or_re in (("IL_ID", mask_israeli_id), ("EMAIL", _EMAIL_RE), ("IL_PHONE", _IL_PHONE_RE)):
        updated = fn_or_re(masked) if callable(fn_or_re) else fn_or_re.sub(f"[REDACTED_{label}]", masked)
        if updated != masked:
            masked = updated
            if label not in entities:
                entities.append(label)
    return masked, entities


def _resolve_target_window(goal: str, window_title: str) -> str:
    if window_title.strip():
        return window_title.strip()
    low = goal.lower()
    return next((label for tok, label in _APP_HINTS if tok in low), "Active Window")


def _extract_typing_payload(goal: str) -> str:
    if m := _QUOTED_RE.search(goal):
        return m.group(1).strip()
    if m := _WRITE_RE.search(goal):
        return m.group(1).strip(" .")
    return goal.strip()[:160]


def _check_unsafe_goal(goal: str, window_title: str, requested_hotkeys: list[str] | None) -> None:
    if hk := _DENIED_HOTKEY_RE.search(f"{goal} {window_title}"):
        raise ValueError(f"Unsafe hotkey denied in plan request: {hk.group(0)}")
    for combo in requested_hotkeys or []:
        validate_hotkey(combo)
    if (denied := check_hard_deny_window(f"{goal} {window_title}")) is not None:
        raise PermissionError(f"Hard-deny target blocked during planning: {denied}")


def _build_steps(goal: str, target_window: str, requested_hotkeys: list[str] | None, limit: int) -> list[AutopilotStep]:
    low = goal.lower()
    raw = [AutopilotStep(step_index=1, action="focus_window", target_window=target_window, description=f"Focus '{target_window}'")]
    if any(k in low for k in ("double click", "double-click", "קליק כפול")):
        raw.append(AutopilotStep(step_index=1, action="double_click", target_window=target_window, x=640, y=360, description=f"Double-click in '{target_window}'"))
    elif any(k in low for k in ("click", "לחץ", "קליק")):
        raw.append(AutopilotStep(step_index=1, action="click", target_window=target_window, x=640, y=360, description=f"Click in '{target_window}'"))
    if any(k in low for k in ("write", "type", "summary", "note", "כתוב", "הקלד", "לכתוב", "סיכום")):
        if not any(s.action in ("click", "double_click") for s in raw):
            raw.append(AutopilotStep(step_index=1, action="click", target_window=target_window, x=640, y=360, description="Focus editable area"))
        raw.append(AutopilotStep(step_index=1, action="type_text", target_window=target_window, text=_extract_typing_payload(goal), description=f"Type redacted text into '{target_window}'"))
    for keywords, keys, desc in _HOTKEY_RULES:
        if any(k in low for k in keywords):
            validate_hotkey(keys)
            raw.append(AutopilotStep(step_index=1, action="hotkey", target_window=target_window, keys=keys, description=desc))
    for combo in requested_hotkeys or []:
        norm = validate_hotkey(combo)
        raw.append(AutopilotStep(step_index=1, action="hotkey", target_window=target_window, keys=norm.split("+"), description=f"Send safe hotkey '{norm}'"))
    if any(k in low for k in ("scroll", "גלול", "גלילה")):
        amt = 300 if any(u in low for u in ("up", "למעלה")) else -300
        raw.append(AutopilotStep(step_index=1, action="scroll", target_window=target_window, scroll_amount=amt, description=f"Scroll {'up' if amt > 0 else 'down'}"))
    if len(raw) < limit:
        raw.append(AutopilotStep(step_index=1, action="wait", target_window=target_window, wait_ms=300, description="Verify desktop state"))
    return [step.model_copy(update={"step_index": i}) for i, step in enumerate(raw[:limit], start=1)]


def save_autopilot_plan(plan: AutopilotPlan) -> AutopilotPlan:
    """Persist a planned desktop workflow in the in-memory store."""
    with _PLAN_LOCK:
        _PLAN_STORE[plan.plan_id] = plan
    return plan


def get_autopilot_plan(plan_id: str, *, tenant_id: str | None = None) -> AutopilotPlan | None:
    """Retrieve a plan by ID, enforcing tenant_id isolation when supplied."""
    with _PLAN_LOCK:
        plan = _PLAN_STORE.get((plan_id or "").strip())
    return None if plan is None or (tenant_id is not None and plan.tenant_id != tenant_id) else plan


def list_autopilot_plans(*, tenant_id: str = "default", limit: int = 20) -> list[AutopilotPlan]:
    """List plans scoped strictly to tenant_id."""
    tid = (tenant_id or "default").strip() or "default"
    with _PLAN_LOCK:
        items = [p for p in _PLAN_STORE.values() if p.tenant_id == tid]
    return sorted(items, key=lambda p: p.created_at, reverse=True)[: max(1, min(limit, 100))]


def mark_plan_aborted(plan_id: str, *, tenant_id: str | None = None, reason: str = "aborted_by_user") -> AutopilotPlan | None:
    """Mark a stored plan as aborted (enforces tenant_id isolation when supplied)."""
    del reason
    with _PLAN_LOCK:
        plan = _PLAN_STORE.get((plan_id or "").strip())
        if plan is None or (tenant_id is not None and plan.tenant_id != tenant_id):
            return None
        updated = plan.model_copy(update={"status": "aborted", "executed": False})
        _PLAN_STORE[updated.plan_id] = updated
        return updated


def clear_autopilot_plans() -> None:
    """Clear in-memory plan store (test helper)."""
    with _PLAN_LOCK:
        _PLAN_STORE.clear()


def plan_desktop_task(
    goal: str, window_title: str = "", screen_context: str = "", *,
    tenant_id: str = "default", plan_id: str | None = None,
    requested_hotkeys: list[str] | None = None, max_steps: int = AUTOPILOT_MAX_STEPS, persist: bool = True,
) -> AutopilotPlan:
    """Generate a deterministic 1..8 step dry-run plan with <untrusted_data> and PII redaction."""
    raw_goal = (goal or "").strip()
    if not raw_goal:
        raise ValueError("Autopilot goal must not be empty.")
    _check_unsafe_goal(raw_goal, window_title, requested_hotkeys)
    limit = max(AUTOPILOT_MIN_STEPS, min(int(max_steps), AUTOPILOT_MAX_STEPS))
    masked_goal, g_ent = _redact_all(raw_goal)
    masked_title, t_ent = _redact_all(_resolve_target_window(raw_goal, window_title))
    masked_ctx, c_ent = _redact_all(screen_context or "")
    plan = AutopilotPlan(
        plan_id=(plan_id or "").strip() or f"ap_{uuid4().hex[:12]}",
        tenant_id=(tenant_id or "default").strip() or "default",
        goal=masked_goal[:2000],
        window_title=masked_title[:256],
        steps=_build_steps(masked_goal, masked_title, requested_hotkeys, limit),
        screen_context_wrapped=wrap_untrusted_data(masked_ctx, source="pc_screen"),
        dry_run=True, hitl_required=True, executed=False, allow_auto_approve=False,
        approval_action=AUTOPILOT_APPROVAL_ACTION, risk_level="CRITICAL", ttl_seconds=600,
        masked_entities=list(dict.fromkeys([*g_ent, *t_ent, *c_ent])), status="planned",
    )
    return save_autopilot_plan(plan) if persist else plan


__all__ = [
    "clear_autopilot_plans", "get_autopilot_plan", "list_autopilot_plans",
    "mark_plan_aborted", "plan_desktop_task", "save_autopilot_plan",
]

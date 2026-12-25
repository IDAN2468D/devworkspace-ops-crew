"""Phase 37: Bounded Vision-to-Action Desktop Autopilot planner (dry-run, PII-redacted)."""
from __future__ import annotations

import ipaddress
import re
import threading
from urllib.parse import urlsplit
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
_UNSAFE_SCHEME_RE = re.compile(r"(?:file://|http://|javascript:)", re.I)
_HTTPS_URL_RE = re.compile(r"https://[^\s\"'<>)\]]+", re.I)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IL_PHONE_RE = re.compile(r"\b(?:\+972[- ]?|0)[2-9]\d?[- ]?\d{7}\b")
_QUOTED_RE = re.compile(r"""["'“]([^"'”]{1,240})["'”]""")
_WRITE_RE = re.compile(r"(?:write|type|enter|כתוב|הקלד|לכתוב)\s+(?:text\s+)?(.{1,240})", re.I)
_VISION_CLICK_RE = re.compile(r"(?:vision[_\s]click(?:\s+on)?|מצא\s+ולחץ(?:\s+על)?|לחץ\s+על\s+הכפתור|click\s+on|לחץ\s+על)\s+([^,.\n]{1,120})", re.I)
_CLAUSE_SPLIT_RE = re.compile(r"\s+(?:and|then|ואז|ולאחר)\s+", re.I)
_DRAG_COORDS_RE = re.compile(r"(\d{1,4})\s*[,x:]\s*(\d{1,4})\s*(?:to|->|ל|עד)\s*(\d{1,4})\s*[,x:]\s*(\d{1,4})", re.I)
_APP_HINTS: tuple[tuple[str, str], ...] = (
    ("notepad", "Notepad"), ("פנקס", "Notepad"), ("vscode", "Visual Studio Code"), ("vs code", "Visual Studio Code"),
    ("cursor", "Cursor"), ("chrome", "Google Chrome"), ("edge", "Microsoft Edge"), ("explorer", "File Explorer"), ("calculator", "Calculator"), ("מחשבון", "Calculator"),
)
_HOTKEY_RULES: tuple[tuple[tuple[str, ...], list[str], str], ...] = (
    (("select all", "בחר הכל"), ["ctrl", "a"], "Select all"), (("copy", "העתק"), ["ctrl", "c"], "Copy selection"),
    (("paste", "הדבק"), ["ctrl", "v"], "Paste clipboard"), (("undo", "בטל"), ["ctrl", "z"], "Undo last action"),
    (("find", "search", "חפש"), ["ctrl", "f"], "Open find dialog"), (("save", "שמור"), ["ctrl", "s"], "Save document"),
    (("address bar", "שורת כתובת", "ctrl+l"), ["ctrl", "l"], "Focus address bar"), (("new tab", "לשונית חדשה", "ctrl+t"), ["ctrl", "t"], "Open new tab"),
    (("close tab", "סגור לשונית", "ctrl+w"), ["ctrl", "w"], "Close current tab"), (("command palette", "פלטת פקודות", "ctrl+shift+p"), ["ctrl", "shift", "p"], "Open command palette"),
    (("refresh", "reload", "רענן", "f5"), ["f5"], "Refresh active view"), (("escape", "press esc", "סגור תפריט"), ["esc"], "Dismiss dialog"),
    (("press enter", "אנטר"), ["enter"], "Confirm Enter"),
)
_PLAN_LOCK, _PLAN_STORE = threading.Lock(), {}


def _redact_all(text: str) -> tuple[str, list[str]]:
    masked, entities = redact_screen_pii(text or "")
    masked, extra = mask_pii_and_secrets(masked)
    entities = list(dict.fromkeys([*entities, *extra]))
    for label, fn_or_re in (("IL_ID", mask_israeli_id), ("EMAIL", _EMAIL_RE), ("IL_PHONE", _IL_PHONE_RE)):
        updated = fn_or_re(masked) if callable(fn_or_re) else fn_or_re.sub(f"[REDACTED_{label}]", masked)
        if updated != masked:
            masked, entities = updated, entities if label in entities else [*entities, label]
    return masked, entities


def _extract_safe_https_url(goal: str) -> str | None:
    if bad := _UNSAFE_SCHEME_RE.search(goal):
        raise ValueError(f"UNSAFE_URL: unsupported scheme blocked in goal: {bad.group(0)}")
    if not (m := _HTTPS_URL_RE.search(goal)):
        return None
    url = m.group(0).rstrip(".,;:")
    p = urlsplit(url)
    if len(url) > 2048 or p.scheme.lower() != "https" or not p.hostname or p.username or p.password:
        raise ValueError("UNSAFE_URL: invalid or credentialed https URL.")
    host = p.hostname.lower().strip("[]")
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError(f"UNSAFE_URL: local host blocked: {host}")
    if (denied := check_hard_deny_window(host) or check_hard_deny_window(f"{host}{p.path}")) is not None:
        raise PermissionError(f"Hard-deny URL blocked during planning: {denied}")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url
    if any((ip.is_private, ip.is_loopback, ip.is_link_local, ip.is_multicast, ip.is_reserved, ip.is_unspecified)):
        raise ValueError(f"UNSAFE_URL: non-public IP literal blocked: {host}")
    return url


def _extract_vision_target(goal: str) -> str | None:
    if m := _VISION_CLICK_RE.search(goal):
        return _CLAUSE_SPLIT_RE.split(m.group(1), maxsplit=1)[0].strip(" \"'“”.,;:")[:120] or "UI target"
    return "UI target" if any(k in goal.lower() for k in ("vision click", "vision_click", "מצא ולחץ", "לחץ על הכפתור")) else None


def _check_unsafe_goal(goal: str, window_title: str, requested_hotkeys: list[str] | None) -> str | None:
    if hk := _DENIED_HOTKEY_RE.search(f"{goal} {window_title}"):
        raise ValueError(f"Unsafe hotkey denied in plan request: {hk.group(0)}")
    for combo in requested_hotkeys or []:
        validate_hotkey(combo)
    safe_url = _extract_safe_https_url(goal)
    if (denied := check_hard_deny_window(f"{goal} {window_title}")) is not None:
        raise PermissionError(f"Hard-deny target blocked during planning: {denied}")
    return safe_url


def _build_steps(goal: str, target: str, requested_hotkeys: list[str] | None, limit: int, safe_url: str | None = None) -> list[AutopilotStep]:
    low = goal.lower()
    mk = lambda **kw: AutopilotStep(step_index=1, target_window=target, **kw)  # noqa: E731
    raw = [mk(action="focus_window", description=f"Focus '{target}'")]
    if safe_url:
        raw.append(mk(action="open_url", url=safe_url, description=f"Open URL '{urlsplit(safe_url).netloc}'"))
    if any(k in low for k in ("double click", "double-click", "קליק כפול")):
        raw.append(mk(action="double_click", x=640, y=360, description=f"Double-click in '{target}'"))
    elif any(k in low for k in ("right click", "right-click", "קליק ימני", "לחיצה ימנית")):
        raw.append(mk(action="right_click", x=640, y=360, description=f"Right-click in '{target}'"))
    elif (vt := _extract_vision_target(goal)) is not None:
        raw.append(mk(action="vision_click", target_description=vt, description=f"Vision click '{vt}'"))
    elif any(k in low for k in ("click", "לחץ", "קליק")):
        raw.append(mk(action="click", x=640, y=360, description=f"Click in '{target}'"))
    if any(k in low for k in ("drag", "גרור")):
        c = tuple(int(v) for v in m.groups()) if (m := _DRAG_COORDS_RE.search(goal)) else (320, 360, 640, 360)
        x1, y1, x2, y2 = min(7680, c[0]), min(4320, c[1]), min(7680, c[2]), min(4320, c[3])
        raw.append(mk(action="drag", x=x1, y=y1, end_x=x2, end_y=y2, description=f"Drag ({x1},{y1}) to ({x2},{y2})"))
    if any(k in low for k in ("write", "type", "summary", "note", "כתוב", "הקלד", "לכתוב", "סיכום")):
        qm, wm = _QUOTED_RE.search(goal), _WRITE_RE.search(goal)
        payload = qm.group(1).strip() if qm else (wm.group(1).strip(" .") if wm else goal.strip()[:160])
        if not (safe_url and payload.rstrip(".,;:") == safe_url):
            if not any(s.action in ("click", "double_click", "vision_click") for s in raw):
                raw.append(mk(action="click", x=640, y=360, description="Focus editable area"))
            raw.append(mk(action="type_text", text=payload, description=f"Type redacted text into '{target}'"))
    for keywords, keys, desc in _HOTKEY_RULES:
        if any(k in low for k in keywords):
            validate_hotkey(keys)
            raw.append(mk(action="hotkey", keys=keys, description=desc))
    for combo in requested_hotkeys or []:
        norm = validate_hotkey(combo)
        raw.append(mk(action="hotkey", keys=norm.split("+"), description=f"Send safe hotkey '{norm}'"))
    if any(k in low for k in ("scroll", "גלול", "גלילה")):
        amt = 300 if any(u in low for u in ("up", "למעלה")) else -300
        raw.append(mk(action="scroll", scroll_amount=amt, description=f"Scroll {'up' if amt > 0 else 'down'}"))
    if len(raw) < limit:
        raw.append(mk(action="wait", wait_ms=300, description="Verify desktop state"))
    return [s.model_copy(update={"step_index": i}) for i, s in enumerate(raw[:limit], start=1)]


def save_autopilot_plan(plan: AutopilotPlan) -> AutopilotPlan:
    with _PLAN_LOCK:
        _PLAN_STORE[plan.plan_id] = plan
    return plan

def get_autopilot_plan(plan_id: str, *, tenant_id: str | None = None) -> AutopilotPlan | None:
    with _PLAN_LOCK:
        plan = _PLAN_STORE.get((plan_id or "").strip())
    return None if plan is None or (tenant_id is not None and plan.tenant_id != tenant_id) else plan

def list_autopilot_plans(*, tenant_id: str = "default", limit: int = 20) -> list[AutopilotPlan]:
    tid = (tenant_id or "default").strip() or "default"
    with _PLAN_LOCK:
        items = [p for p in _PLAN_STORE.values() if p.tenant_id == tid]
    return sorted(items, key=lambda p: p.created_at, reverse=True)[: max(1, min(limit, 100))]

def mark_plan_aborted(plan_id: str, *, tenant_id: str | None = None, reason: str = "aborted_by_user") -> AutopilotPlan | None:
    del reason
    with _PLAN_LOCK:
        plan = _PLAN_STORE.get((plan_id or "").strip())
        if plan is None or (tenant_id is not None and plan.tenant_id != tenant_id):
            return None
        _PLAN_STORE[plan.plan_id] = (updated := plan.model_copy(update={"status": "aborted", "executed": False}))
        return updated

def clear_autopilot_plans() -> None:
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
    safe_url = _check_unsafe_goal(raw_goal, window_title, requested_hotkeys)
    limit = max(AUTOPILOT_MIN_STEPS, min(int(max_steps), AUTOPILOT_MAX_STEPS))
    masked_goal, g_ent = _redact_all(raw_goal)
    win = window_title.strip() or next((lbl for tok, lbl in _APP_HINTS if tok in raw_goal.lower()), "Active Window")
    masked_title, t_ent = _redact_all(win)
    masked_ctx, c_ent = _redact_all(screen_context or "")
    plan = AutopilotPlan(
        plan_id=(plan_id or "").strip() or f"ap_{uuid4().hex[:12]}", tenant_id=(tenant_id or "default").strip() or "default", goal=masked_goal[:2000],
        window_title=masked_title[:256], steps=_build_steps(masked_goal, masked_title, requested_hotkeys, limit, safe_url),
        screen_context_wrapped=wrap_untrusted_data(masked_ctx, source="pc_screen"), dry_run=True, hitl_required=True, executed=False, allow_auto_approve=False,
        approval_action=AUTOPILOT_APPROVAL_ACTION, risk_level="CRITICAL", ttl_seconds=600, masked_entities=list(dict.fromkeys([*g_ent, *t_ent, *c_ent])), status="planned",
    )
    return save_autopilot_plan(plan) if persist else plan


__all__ = ["clear_autopilot_plans", "get_autopilot_plan", "list_autopilot_plans", "mark_plan_aborted", "plan_desktop_task", "save_autopilot_plan"]

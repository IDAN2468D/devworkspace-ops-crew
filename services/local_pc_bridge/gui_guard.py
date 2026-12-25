"""Phase 22 GUI guards: unbypassable Hard Deny-List, allowlist, PII redaction, and bounds."""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence

from services.local_pc_bridge.app_catalog import resolve_app_executable
from shared.schemas_phase22 import PCGuiActionRequest

HARD_DENY_WINDOW_TOKENS: tuple[str, ...] = (
    # Banking & financial portals (EN + HE)
    "bank", "banking", "paypal", "stripe", "chase", "wellsfargo", "citibank", "hsbc",
    "revolut", "wise", "coinbase", "binance",
    "בנק", "לאומי", "הפועלים", "פועלים", "דיסקונט", "מזרחי", "טפחות",
    "בינלאומי", "יהב", "מרכנתיל", "אשראי", "כאל", "מקס", "ישראכרט", "פייבוקס",
    # Password managers & keychains
    "1password", "bitwarden", "keepass", "lastpass", "dashlane",
    "keychain", "credential manager", "password vault", "מנהל הסיסמאות",
    # UAC, Admin, Registry & OS security consoles
    "uac", "user account control", "consent.exe", "regedit", "registry editor",
    "mmc.exe", "group policy", "gpedit", "lsass", "taskmgr", "task manager",
    "run as administrator", "בקרת חשבון משתמש",
)

SCREEN_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,})\b")),
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("SECRET_ASSIGNMENT", re.compile(r"\b(password|passwd|secret|api[_\s-]?key|access[_\s-]?token|סיסמה)\s*[:=]\s*\S+", re.I)),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_ID", re.compile(r"(?:ת\.?ז\.?|ID)\s*[:#-]?\s*\d{8,9}\b", re.I)),
    ("SSN_OR_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


def check_hard_deny_window(window_title: str, process_name: str = "") -> str | None:
    """Return matching unbypassable deny-list token if window/process is sensitive."""
    haystack = f"{window_title or ''} {process_name or ''}".lower()
    for token in HARD_DENY_WINDOW_TOKENS:
        if token in haystack:
            return token
    return None


_WINDOW_ALIASES: dict[str, tuple[str, ...]] = {
    "notepad": ("notepad", "פנקס רשימות"),
    "calculator": ("calculator", "מחשבון"),
}
_WINDOW_TO_APP_KEY: tuple[tuple[str, str], ...] = (
    ("notepad", "notepad"), ("פנקס רשימות", "notepad"), ("visual studio code", "vscode"),
    ("vscode", "vscode"), ("cursor", "cursor"), ("chrome", "chrome"), ("edge", "edge"),
    ("explorer", "explorer"), ("calculator", "calc"), ("מחשבון", "calc"),
    ("windows terminal", "terminal"), ("spotify", "spotify"), ("antigravity", "antigravity"),
)


def window_title_variants(token: str) -> tuple[str, ...]:
    """Return lowercase EN/HE window title variants for a given allowlist/target token."""
    low = (token or "").strip().lower()
    return _WINDOW_ALIASES.get(low, (low,)) if low else ()


def ensure_window_focused(
    target: str, focus_fn: Callable[[str], bool], allowed_apps: Mapping[str, str] | None = None,
) -> bool:
    """Focus target window; if closed and allowlisted in PC_ALLOWED_APPS, launch (shell=False) and focus."""
    if focus_fn(target):
        return True
    if not allowed_apps or check_hard_deny_window(target) is not None:
        return False
    low = (target or "").strip().lower()
    app_key = next((k for tok, k in _WINDOW_TO_APP_KEY if tok in low and k in allowed_apps), None)
    if not app_key:
        return False
    subprocess.Popen([resolve_app_executable(app_key, allowed_apps[app_key])], shell=False)
    for _ in range(12):
        time.sleep(0.25)
        if focus_fn(target):
            return True
    return False


def validate_gui_window(
    window_title: str,
    allowed_windows: Sequence[str],
    *,
    process_name: str = "",
) -> tuple[bool, str]:
    """Enforce Hard Deny-List FIRST (unbypassable), then PC_ALLOWED_GUI_WINDOWS allowlist."""
    title = (window_title or "").strip()
    if not title:
        return False, "empty_window_title"
    denied = check_hard_deny_window(title, process_name)
    if denied is not None:
        return False, f"hard_deny:{denied}"
    cleaned_allow = tuple(tok.strip().lower() for tok in allowed_windows if tok and tok.strip())
    if not cleaned_allow:
        return False, "gui_allowlist_empty"
    title_low, proc_low = title.lower(), (process_name or "").strip().lower()
    if any(v in title_low or (proc_low and v in proc_low) for tok in cleaned_allow for v in window_title_variants(tok)):
        return True, "ok"
    return False, "not_in_gui_allowlist"


def redact_screen_pii(text: str) -> tuple[str, list[str]]:
    """Mask secrets, tokens, cards, IDs, phones, and emails in window titles or screen text."""
    masked, entities = text or "", []
    for label, pattern in SCREEN_PII_PATTERNS:
        if pattern.search(masked):
            masked = pattern.sub(f"[REDACTED_{label}]", masked)
            entities.append(label)
    return masked, entities


def bound_resolution(
    width: int,
    height: int,
    *,
    max_width: int = 1280,
    max_height: int = 720,
) -> tuple[int, int]:
    """Clamp requested capture dimensions strictly within safe ceiling bounds."""
    cap_w, cap_h = max(64, int(max_width)), max(64, int(max_height))
    req_w, req_h = max(64, int(width)), max(64, int(height))
    scale = min(1.0, cap_w / req_w, cap_h / req_h)
    return max(64, int(round(req_w * scale))), max(64, int(round(req_h * scale)))


def build_gui_dry_run_preview(req: PCGuiActionRequest, *, masked_text: str = "") -> str:
    """Build concise human-readable dry-run preview for CRITICAL HITL review."""
    if req.action_type == "focus_window":
        return f"DRY_RUN focus_window target='{req.window_title}'"
    if req.action_type == "gui_click":
        return f"DRY_RUN gui_click ({req.button}) target='{req.window_title}' at ({req.x}, {req.y})"
    return f"DRY_RUN gui_type_text target='{req.window_title}' text='{masked_text}'"

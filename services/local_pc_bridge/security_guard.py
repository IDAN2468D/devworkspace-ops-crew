"""Zero-Trust security guards for Local PC Ops Bridge (Phase 18)."""

from __future__ import annotations

import hashlib
import hmac
import re
import threading
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath

HARD_DENY_SUBSTRINGS: tuple[str, ...] = (
    "c:/windows",
    "/windows/system32",
    "/system32",
    "/syswow64",
    "appdata/local/google/chrome/user data",
    "id_rsa",
    "id_ed25519",
)

HARD_DENY_SEGMENTS: frozenset[str] = frozenset({".ssh", "secrets", "system32", "syswow64"})
SENSITIVE_WINDOW_KEYWORDS: tuple[str, ...] = ("1password", "bitwarden", "keepass", "incognito", "inprivate", ".env")
SHELL_META_CHARS: tuple[str, ...] = (";", "|", "&", "`", "$", ">", "<", "\n", "\r", "\x00")
FORBIDDEN_PS_TOKENS: tuple[str, ...] = (
    "encodedcommand", "-enc", "iex", "invoke-expression",
    "downloadstring", "frombase64string", "remove-item", "rm -rf",
)
_ENV_SEGMENT_RE = re.compile(r"^\.env(\..+)?$", re.IGNORECASE)


def is_sensitive_window_title(window_title: str) -> tuple[bool, str | None]:
    """Return (True, matched_keyword) if active window title indicates sensitive/private content."""
    low = (window_title or "").strip().lower()
    for kw in SENSITIVE_WINDOW_KEYWORDS:
        if kw in low:
            return True, kw
    return False, None


def _normalize_slash(value: str) -> str:
    return value.replace("\\", "/").lower()


def _check_hard_deny(raw_or_resolved: str) -> None:
    norm = _normalize_slash(raw_or_resolved)
    for blocked in HARD_DENY_SUBSTRINGS:
        if blocked in norm:
            raise PermissionError(f"Access denied by hard deny-list rule: '{blocked}'.")
    win_parts = [p.lower() for p in PureWindowsPath(raw_or_resolved).parts]
    posix_parts = [p.lower() for p in norm.split("/") if p]
    for seg in (*win_parts, *posix_parts):
        if seg in HARD_DENY_SEGMENTS or _ENV_SEGMENT_RE.match(seg):
            raise PermissionError(f"Access denied to protected path segment: '{seg}'.")


def validate_path_in_allowlist(path: str | Path, allowed_roots: Sequence[str | Path]) -> Path:
    """Resolve a path and enforce allowlist containment, no traversal, and hard deny-list."""
    raw = str(path or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError("Path must be non-empty and free of null bytes.")
    if not allowed_roots:
        raise PermissionError("PC_ALLOWED_ROOTS is empty; all file access is denied.")

    _check_hard_deny(raw)
    if ".." in raw.replace("\\", "/").split("/"):
        raise PermissionError("Path traversal ('..') is strictly forbidden.")

    resolved = Path(raw).expanduser().resolve(strict=False)
    _check_hard_deny(str(resolved))

    for root in allowed_roots:
        resolved_root = Path(root).expanduser().resolve(strict=False)
        if resolved == resolved_root or resolved.is_relative_to(resolved_root):
            return resolved
    raise PermissionError(f"Path '{resolved}' is outside PC_ALLOWED_ROOTS.")


def validate_safe_arg(arg: str) -> str:
    """Block shell metacharacters and dangerous PowerShell tokens in arguments."""
    value = str(arg)
    for ch in SHELL_META_CHARS:
        if ch in value:
            raise PermissionError(f"Forbidden shell metacharacter detected in argument: {ch!r}.")
    lowered = value.lower()
    for token in FORBIDDEN_PS_TOKENS:
        if token in lowered:
            raise PermissionError(f"Forbidden PowerShell token detected: '{token}'.")
    return value


def validate_powershell_alias(
    alias: str,
    args: Sequence[str] = (),
    allowed_aliases: Mapping[str, Sequence[str]] | Sequence[str] = (),
) -> str:
    """Allow only pre-approved PowerShell aliases with strictly sanitized arguments."""
    raw_alias = str(alias or "").strip()
    if not raw_alias:
        raise PermissionError("PowerShell command_alias cannot be empty.")
    validate_safe_arg(raw_alias)
    if any(ch.isspace() for ch in raw_alias):
        raise PermissionError("Arbitrary PowerShell commands are forbidden; use a registered alias.")
    clean_alias = raw_alias.lower()
    allowed_set = (
        {k.lower() for k in allowed_aliases.keys()}
        if isinstance(allowed_aliases, Mapping)
        else {str(k).strip().lower() for k in allowed_aliases}
    )
    if clean_alias not in allowed_set:
        raise PermissionError(f"PowerShell alias '{clean_alias}' is not in PC_ALLOWED_PS_ALIASES.")
    for arg in args:
        validate_safe_arg(arg)
    return clean_alias


def compute_bridge_hmac(secret: str, timestamp_str: str, body_bytes: bytes) -> str:
    """Compute hex HMAC-SHA256 over '<timestamp>.<body>'."""
    message = f"{timestamp_str}.".encode() + (body_bytes or b"")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_bridge_hmac(
    secret: str,
    timestamp_str: str | None,
    body_bytes: bytes,
    signature: str | None,
    *,
    max_skew_seconds: int = 60,
    now_ts: float | None = None,
) -> tuple[bool, str]:
    """Constant-time HMAC-SHA256 verification with anti-replay timestamp window."""
    if not secret:
        return False, "bridge_secret_unconfigured"
    if not timestamp_str or not signature:
        return False, "missing_hmac_headers"
    try:
        req_ts = float(timestamp_str.strip())
    except ValueError:
        return False, "invalid_timestamp"
    current = time.time() if now_ts is None else now_ts
    if abs(current - req_ts) > max_skew_seconds:
        return False, "timestamp_expired_replay_guard"
    provided = signature.strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:].strip()
    expected = compute_bridge_hmac(secret, timestamp_str.strip(), body_bytes)
    if not hmac.compare_digest(expected, provided):
        return False, "invalid_signature"
    return True, "ok"


class KillSwitchState:
    """Thread-safe emergency Kill Switch locking all non-health bridge endpoints."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._killed = False
        self._reason = ""
        self._killed_at: datetime | None = None
        self._triggered_by = ""

    @property
    def killed(self) -> bool:
        with self._lock:
            return self._killed

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "killed": self._killed,
                "reason": self._reason,
                "triggered_by": self._triggered_by,
                "killed_at": self._killed_at.isoformat() if self._killed_at else None,
            }

    def activate(self, reason: str = "Emergency /pc stop", triggered_by: str = "admin") -> dict[str, object]:
        with self._lock:
            self._killed = True
            self._reason = reason
            self._triggered_by = triggered_by
            self._killed_at = datetime.now(UTC)
        return self.snapshot()

    def reset_local(self) -> None:
        """Reset only via explicit local host action (never exposed over HTTP)."""
        with self._lock:
            self._killed = False
            self._reason = ""
            self._triggered_by = ""
            self._killed_at = None

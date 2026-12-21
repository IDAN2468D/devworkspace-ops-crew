"""Read-Only MCP tool to detect OpenSpec drift and frozen-path violations."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_CHANGE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_SECRET_RE = re.compile(r"(?i)(?:sk-[a-z0-9_-]{8,}|akia[0-9a-z]{12,}|bearer\s+\S+|(?:api[_-]?key|secret|token|password)\s*[=:]\s*\S+)")
_WINDOWS_ABS_RE = re.compile(r"^[a-zA-Z]:")
_MAX_CHANGED_FILES, _MAX_FIELD_LEN = 200, 240
_GOVERNED_PREFIXES = ("services/", "shared/")
_SENSITIVE_NAMES = frozenset({".env", "secrets"})


def _sanitize(value: str, max_len: int = _MAX_FIELD_LEN) -> str:
    return _SECRET_RE.sub("[REDACTED]", _CONTROL_CHARS_RE.sub("", str(value or "")).strip())[:max_len]


def _error_response(code: str, msg: str, *, violation_type: str, value: str = "") -> dict[str, Any]:
    safe_msg = _sanitize(msg)
    entry: dict[str, Any] = {"type": violation_type, "message": safe_msg}
    if value:
        entry["path"] = _sanitize(value)
    return {
        "status": "error", "error_code": code, "has_drift": True, "active_changes": [],
        "drifted_files": [], "violations": [entry], "missing_spec_updates": [], "summary": safe_msg,
    }


def _normalize_rel_path(raw: str, root_resolved: Path) -> tuple[str | None, str | None]:
    if not isinstance(raw, str) or "\x00" in raw:
        return None, "Invalid or null-byte path rejected."
    norm = raw.strip().replace("\\", "/")
    if not norm:
        return None, "Empty path entry rejected."
    while norm.startswith("./"):
        norm = norm[2:]
    if norm.startswith("/") or _WINDOWS_ABS_RE.match(norm):
        return None, f"Absolute path outside repository root rejected: {_sanitize(raw)}"
    parts = [p for p in norm.split("/") if p]
    if ".." in parts:
        return None, f"Path traversal sequence rejected: {_sanitize(raw)}"
    try:
        (root_resolved / Path(*parts)).resolve().relative_to(root_resolved)
    except ValueError:
        return None, f"Resolved path escapes repository root: {_sanitize(raw)}"
    return "/".join(parts), None


def _is_sensitive_path(norm_path: str) -> bool:
    return any(p in _SENSITIVE_NAMES or p.startswith(".env.") for p in norm_path.lower().split("/"))


def _missing_change_artifacts(change_dir: Path, name: str) -> list[str]:
    missing: list[str] = []
    if not (change_dir / "proposal.md").is_file():
        missing.append(f"openspec/changes/{name}/proposal.md")
    specs_dir = change_dir / "specs"
    if not (specs_dir.is_dir() and any(specs_dir.glob("*/spec.md"))):
        missing.append(f"openspec/changes/{name}/specs/*/spec.md")
    return missing


def _list_active_changes(changes_dir: Path) -> tuple[list[str], list[str]]:
    if not changes_dir.is_dir():
        return [], []
    all_active, valid_active = [], []
    for entry in sorted(changes_dir.iterdir()):
        if not entry.is_dir() or entry.name == "archive" or entry.name.startswith("."):
            continue
        if not _CHANGE_NAME_RE.match(entry.name):
            continue
        all_active.append(entry.name)
        if not _missing_change_artifacts(entry, entry.name):
            valid_active.append(entry.name)
    return all_active, valid_active


async def check_openspec_drift(
    changed_files: list[str],
    change_name: str | None = None,
    repo_root: str = ".",
) -> dict[str, Any]:
    """Validate changed files against active OpenSpec changes and frozen legacy paths (Read-Only)."""
    if not isinstance(changed_files, list) or not (1 <= len(changed_files) <= _MAX_CHANGED_FILES):
        return _error_response("INVALID_CHANGED_FILES", f"changed_files must be a list of 1 to {_MAX_CHANGED_FILES} paths.", violation_type="invalid_changed_files")

    clean_change = (change_name or "").strip()
    if clean_change and not _CHANGE_NAME_RE.match(clean_change):
        return _error_response("INVALID_CHANGE_NAME", f"Invalid change_name '{_sanitize(clean_change)}'.", violation_type="invalid_change_name", value=clean_change)

    root_resolved = Path(repo_root).resolve()
    normalized_files: list[str] = []
    for raw_path in changed_files:
        norm, err = _normalize_rel_path(raw_path, root_resolved)
        if err is not None or norm is None:
            return _error_response("PATH_TRAVERSAL", err or "Invalid path.", violation_type="path_traversal_violation", value=str(raw_path))
        normalized_files.append(norm)

    violations: list[dict[str, Any]] = []
    drifted_files: list[str] = []
    code_files: list[str] = []
    for norm in normalized_files:
        safe_path = _sanitize(norm)
        if _is_sensitive_path(norm):
            violations.append({"type": "sensitive_path_violation", "path": safe_path, "message": "Sensitive path (.env or secrets/) is forbidden."})
            drifted_files.append(safe_path)
        elif norm == "app" or norm.startswith("app/"):
            violations.append({"type": "frozen_path_violation", "path": safe_path, "message": "Legacy monolith path app/ is frozen."})
            drifted_files.append(safe_path)
        elif norm.startswith(_GOVERNED_PREFIXES):
            code_files.append(safe_path)

    changes_dir = root_resolved / "openspec" / "changes"
    active_changes, valid_changes = _list_active_changes(changes_dir)
    missing_spec_updates: list[str] = []

    if clean_change:
        changes_resolved = changes_dir.resolve()
        target_dir = (changes_resolved / clean_change).resolve()
        try:
            target_dir.relative_to(changes_resolved)
        except ValueError:
            return _error_response("INVALID_CHANGE_NAME", "change_name escapes openspec/changes/.", violation_type="invalid_change_name", value=clean_change)
        missing = _missing_change_artifacts(target_dir, clean_change) if target_dir.is_dir() else [
            f"openspec/changes/{clean_change}/proposal.md", f"openspec/changes/{clean_change}/specs/*/spec.md",
        ]
        if missing and (code_files or not target_dir.is_dir() or clean_change in active_changes):
            missing_spec_updates.extend(missing)
            drifted_files.extend(p for p in code_files if p not in drifted_files)
    elif code_files and not valid_changes:
        missing_spec_updates.extend(["openspec/changes/<change>/proposal.md", "openspec/changes/<change>/specs/*/spec.md"])
        drifted_files.extend(p for p in code_files if p not in drifted_files)

    has_drift = bool(violations or missing_spec_updates)
    summary = (
        f"OpenSpec drift detected: {len(violations)} violation(s), {len(missing_spec_updates)} missing artifact(s)."
        if has_drift
        else "No OpenSpec drift detected."
    )
    return {
        "status": "ok", "has_drift": has_drift, "active_changes": active_changes, "drifted_files": drifted_files,
        "violations": violations, "missing_spec_updates": missing_spec_updates, "summary": summary,
    }

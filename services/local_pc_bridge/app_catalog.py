"""Expanded Windows application allowlist and executable resolver for Local PC Bridge."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

DEFAULT_ALLOWED_APPS: dict[str, str] = {
    "vscode": "code",
    "chrome": "chrome",
    "antigravity": "antigravity",
    "spotify": "spotify",
    "terminal": "wt",
    "notepad": "notepad.exe",
    "postman": "postman",
    "docker": "docker",
    "cursor": "cursor",
    "edge": "msedge",
    "explorer": "explorer.exe",
    "calc": "calc.exe",
    "whatsapp": "whatsapp",
    "telegram": "telegram",
    "discord": "discord",
    "teams": "ms-teams",
}


def _find_discord_exe(local_app_data: str) -> str:
    if not local_app_data:
        return ""
    discord_root = Path(local_app_data) / "Discord"
    if not discord_root.is_dir():
        return ""
    matches = sorted(discord_root.glob("app-*/Discord.exe"), reverse=True)
    return str(matches[0]) if matches else ""


def _build_candidates(local_app_data: str, app_data: str, prog_files: str, prog_files_x86: str) -> dict[str, tuple[str, ...]]:
    def _join(base: str, *parts: str) -> str:
        return os.path.join(base, *parts) if base else ""

    return {
        "chrome": (
            _join(prog_files, "Google", "Chrome", "Application", "chrome.exe"),
            _join(prog_files_x86, "Google", "Chrome", "Application", "chrome.exe"),
        ),
        "edge": (
            _join(prog_files_x86, "Microsoft", "Edge", "Application", "msedge.exe"),
            _join(prog_files, "Microsoft", "Edge", "Application", "msedge.exe"),
        ),
        "antigravity": (
            _join(local_app_data, "Programs", "Antigravity", "Antigravity.exe"),
        ),
        "vscode": (
            _join(local_app_data, "Programs", "Microsoft VS Code", "Code.exe"),
            _join(prog_files, "Microsoft VS Code", "Code.exe"),
        ),
        "cursor": (
            _join(local_app_data, "Programs", "cursor", "Cursor.exe"),
            _join(local_app_data, "Programs", "Cursor", "Cursor.exe"),
        ),
        "postman": (
            _join(local_app_data, "Postman", "Postman.exe"),
        ),
        "docker": (
            _join(prog_files, "Docker", "Docker", "Docker Desktop.exe"),
        ),
        "spotify": (
            _join(app_data, "Spotify", "Spotify.exe"),
            _join(local_app_data, "Microsoft", "WindowsApps", "Spotify.exe"),
        ),
        "whatsapp": (
            _join(local_app_data, "Microsoft", "WindowsApps", "WhatsApp.exe"),
            _join(local_app_data, "WhatsApp", "WhatsApp.exe"),
        ),
        "telegram": (
            _join(app_data, "Telegram Desktop", "Telegram.exe"),
            _join(local_app_data, "Microsoft", "WindowsApps", "Telegram.exe"),
        ),
        "discord": (
            _find_discord_exe(local_app_data),
            _join(local_app_data, "Discord", "Update.exe"),
        ),
        "teams": (
            _join(local_app_data, "Microsoft", "WindowsApps", "ms-teams.exe"),
            _join(local_app_data, "Microsoft", "Teams", "current", "Teams.exe"),
        ),
    }


def resolve_app_executable(app_key: str, default_exe: str) -> str:
    """Resolve real Windows executable paths for allowlisted apps (avoids missing PATH/.CMD issues)."""
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    app_data = os.environ.get("APPDATA", "")
    prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    prog_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    candidates = _build_candidates(local_app_data, app_data, prog_files, prog_files_x86)
    for cand in candidates.get(app_key.strip().lower(), ()):
        if cand and Path(cand).exists():
            return cand
    found = shutil.which(default_exe)
    return found or default_exe

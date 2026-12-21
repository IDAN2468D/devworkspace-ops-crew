"""Configuration and hard allowlists for Local PC Ops Bridge (Phase 18)."""

from __future__ import annotations

import os
import shutil
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_ONLY_HOST = "127.0.0.1"

DEFAULT_ALLOWED_APPS: dict[str, str] = {
    "vscode": "code",
    "chrome": "chrome",
    "antigravity": "antigravity",
    "spotify": "spotify",
    "terminal": "wt",
    "notepad": "notepad.exe",
}

def resolve_app_executable(app_key: str, default_exe: str) -> str:
    """Resolve real Windows executable paths for allowlisted apps (avoids missing PATH/.CMD issues)."""
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    app_data = os.environ.get("APPDATA", "")
    candidates: dict[str, tuple[str, ...]] = {
        "chrome": (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ),
        "antigravity": (
            os.path.join(local_app_data, "Programs", "Antigravity", "Antigravity.exe") if local_app_data else "",
        ),
        "vscode": (
            os.path.join(local_app_data, "Programs", "Microsoft VS Code", "Code.exe") if local_app_data else "",
        ),
        "spotify": (
            os.path.join(app_data, "Spotify", "Spotify.exe") if app_data else "",
            os.path.join(local_app_data, "Microsoft", "WindowsApps", "Spotify.exe") if local_app_data else "",
        ),
    }
    for cand in candidates.get(app_key.strip().lower(), ()):
        if cand and Path(cand).exists():
            return cand
    found = shutil.which(default_exe)
    return found or default_exe

PS_ALIAS_COMMANDS: dict[str, tuple[str, ...]] = {
    "git_status": ("git", "status", "--short"),
    "docker_ps": ("docker", "ps", "--format", "table {{.Names}}\t{{.Status}}"),
    "disk_usage": (
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-PSDrive -PSProvider FileSystem | Select-Object Name,Free,Used | ConvertTo-Json -Compress",
    ),
    "clean_temp": (
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-ChildItem -Path $env:TEMP -ErrorAction SilentlyContinue | Measure-Object | Select-Object Count | ConvertTo-Json -Compress",
    ),
    "sys_info": (
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-ComputerInfo -Property OsName,OsVersion | ConvertTo-Json -Compress",
    ),
    "top_procs": (
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5 Name,Id,CPU,WorkingSet64 | ConvertTo-Json -Compress",
    ),
}

DEFAULT_ALLOWED_PS_ALIASES: tuple[str, ...] = tuple(PS_ALIAS_COMMANDS.keys())
DEFAULT_ALLOWED_GUI_WINDOWS: tuple[str, ...] = (
    "visual studio code",
    "vscode",
    "notepad",
    "windows terminal",
    "antigravity",
    "spotify",
)


def validate_bind_host(host: str) -> str:
    """Enforce loopback-only 127.0.0.1 binding (Zero-Trust: block 0.0.0.0 / LAN)."""
    cleaned = (host or "").strip()
    if cleaned != LOOPBACK_ONLY_HOST:
        raise ValueError(
            f"PC_BRIDGE_HOST must be strictly '{LOOPBACK_ONLY_HOST}', got '{cleaned or '<empty>'}'."
        )
    return cleaned


def _default_roots_csv() -> str:
    home = Path.home()
    candidates = [home / "Desktop", home / "Downloads", Path.cwd()]
    return ",".join(str(p) for p in candidates)


class PCBridgeSettings(BaseSettings):
    """Settings for services/local_pc_bridge."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    pc_bridge_host: str = LOOPBACK_ONLY_HOST
    pc_bridge_port: int = 8787
    pc_bridge_secret: str = ""
    pc_bridge_hmac_window_seconds: int = 60
    pc_allowed_roots: str = _default_roots_csv()
    pc_allowed_apps: str = ",".join(DEFAULT_ALLOWED_APPS.keys())
    pc_allowed_ps_aliases: str = ",".join(DEFAULT_ALLOWED_PS_ALIASES)
    pc_allowed_gui_windows: str = ",".join(DEFAULT_ALLOWED_GUI_WINDOWS)
    pc_gui_max_width: int = 1280
    pc_gui_max_height: int = 720
    pc_gui_offline_mock: bool = True

    @field_validator("pc_bridge_host")
    @classmethod
    def _enforce_loopback(cls, value: str) -> str:
        return validate_bind_host(value)

    def parsed_allowed_roots(self) -> list[Path]:
        roots: list[Path] = []
        for item in self.pc_allowed_roots.split(","):
            cleaned = item.strip()
            if cleaned:
                roots.append(Path(cleaned).expanduser())
        return roots

    def parsed_allowed_apps(self) -> dict[str, str]:
        selected: dict[str, str] = {}
        for item in self.pc_allowed_apps.split(","):
            key = item.strip().lower()
            if key in DEFAULT_ALLOWED_APPS:
                selected[key] = DEFAULT_ALLOWED_APPS[key]
        return selected

    def parsed_allowed_ps_aliases(self) -> dict[str, tuple[str, ...]]:
        selected: dict[str, tuple[str, ...]] = {}
        for item in self.pc_allowed_ps_aliases.split(","):
            key = item.strip().lower()
            if key in PS_ALIAS_COMMANDS:
                selected[key] = PS_ALIAS_COMMANDS[key]
        return selected

    def parsed_allowed_gui_windows(self) -> tuple[str, ...]:
        return tuple(item.strip().lower() for item in self.pc_allowed_gui_windows.split(",") if item.strip())


@lru_cache
def get_pc_bridge_settings() -> PCBridgeSettings:
    """Return cached Local PC Bridge settings."""
    return PCBridgeSettings()

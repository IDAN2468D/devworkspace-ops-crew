"""Phase 18 Track 2: MCP Gateway tools & HMAC/In-Memory clients for Local PC Ops Bridge."""

from __future__ import annotations

import json
import time
from typing import Any, Protocol
from uuid import uuid4

import httpx

from services.local_pc_bridge.config import DEFAULT_ALLOWED_APPS, DEFAULT_ALLOWED_PS_ALIASES
from services.local_pc_bridge.security_guard import (
    _check_hard_deny,
    compute_bridge_hmac,
    validate_powershell_alias,
    validate_safe_arg,
)
from services.mcp_server_service.config import get_mcp_server_settings

PC_BRIDGE_HITL_POLICIES: dict[str, dict[str, Any]] = {
    "pc_move_or_organize_files": {"action_type": "pc_file_organize", "risk_level": "MEDIUM", "ttl_seconds": 900, "allow_auto_approve": False},
    "pc_launch_app": {"action_type": "pc_app_launch", "risk_level": "MEDIUM", "ttl_seconds": 600, "allow_auto_approve": False},
    "pc_run_powershell_alias": {"action_type": "pc_powershell_run", "risk_level": "CRITICAL", "ttl_seconds": 600, "allow_auto_approve": False},
}


class PCBridgeClientProtocol(Protocol):
    async def get_stats(self) -> dict[str, Any]: ...
    async def list_files(self, root_path: str, pattern: str = "*", max_entries: int = 100) -> dict[str, Any]: ...
    async def move_file(self, source_path: str, dest_path: str, dry_run: bool = True) -> dict[str, Any]: ...
    async def launch_app(self, app_name: str, args: list[str] | None = None, dry_run: bool = True) -> dict[str, Any]: ...
    async def run_ps_alias(self, command_alias: str, args: list[str] | None = None, timeout_seconds: int = 30, dry_run: bool = True) -> dict[str, Any]: ...
    async def kill(self, reason: str = "Emergency /pc stop", triggered_by: str = "telegram_admin") -> dict[str, Any]: ...


class InMemoryPCBridgeClient:
    """Offline mock client honoring Zero-Trust allowlists, deny-lists, and Kill Switch."""

    def __init__(self, *, allowed_apps: dict[str, str] | None = None) -> None:
        self.allowed_apps = allowed_apps or dict(DEFAULT_ALLOWED_APPS)
        self.killed = False
        self.calls: list[dict[str, Any]] = []

    def _ensure_alive(self) -> None:
        if self.killed:
            raise RuntimeError("Local PC Bridge locked by Kill Switch (503).")

    async def get_stats(self) -> dict[str, Any]:
        self._ensure_alive()
        self.calls.append({"op": "stats"})
        return {"mode": "in_memory_fallback", "cpu_percent": 18.5, "ram_percent": 44.2, "disk_free_gb": 124.8,
                "top_processes": [{"pid": 1024, "name": "python.exe", "cpu_percent": 6.4}]}

    async def list_files(self, root_path: str, pattern: str = "*", max_entries: int = 100) -> dict[str, Any]:
        self._ensure_alive()
        _check_hard_deny(root_path)
        if ".." in root_path.replace("\\", "/").split("/") or ".." in pattern:
            raise PermissionError("Path traversal ('..') is strictly forbidden.")
        entries = [{"name": "report.pdf", "path": f"{root_path}/report.pdf", "is_dir": False, "size_bytes": 4096}]
        self.calls.append({"op": "list_files", "root_path": root_path, "pattern": pattern})
        return {"request_id": f"mem_{uuid4().hex[:8]}", "action_type": "pc_list_files", "status": "ok",
                "stdout": json.dumps({"root": root_path, "count": len(entries[:max_entries]), "entries": entries[:max_entries]}), "mode": "in_memory_fallback"}

    async def move_file(self, source_path: str, dest_path: str, dry_run: bool = True) -> dict[str, Any]:
        self._ensure_alive()
        _check_hard_deny(source_path)
        _check_hard_deny(dest_path)
        if ".." in source_path.replace("\\", "/").split("/") or ".." in dest_path.replace("\\", "/").split("/"):
            raise PermissionError("Path traversal ('..') is strictly forbidden.")
        preview = f"[DRY-RUN] Move '{source_path}' -> '{dest_path}'"
        self.calls.append({"op": "move_file", "source_path": source_path, "dest_path": dest_path, "dry_run": dry_run})
        return {"request_id": f"mem_{uuid4().hex[:8]}", "action_type": "pc_file_organize",
                "status": "dry_run" if dry_run else "ok", "dry_run_preview": preview,
                "stdout": "" if dry_run else f"Moved '{source_path}' -> '{dest_path}'", "mode": "in_memory_fallback"}

    async def launch_app(self, app_name: str, args: list[str] | None = None, dry_run: bool = True) -> dict[str, Any]:
        self._ensure_alive()
        key = app_name.strip().lower()
        if key not in self.allowed_apps:
            raise PermissionError(f"App '{key}' is not in PC_ALLOWED_APPS.")
        safe_args = [validate_safe_arg(a) for a in (args or [])]
        preview = f"[DRY-RUN] Launch '{key}' ({self.allowed_apps[key]}) args={safe_args}"
        self.calls.append({"op": "launch_app", "app_name": key, "args": safe_args, "dry_run": dry_run})
        return {"request_id": f"mem_{uuid4().hex[:8]}", "action_type": "pc_app_launch",
                "status": "dry_run" if dry_run else "ok", "dry_run_preview": preview,
                "stdout": "" if dry_run else f"Simulated launch of '{key}'", "mode": "in_memory_fallback"}

    async def run_ps_alias(self, command_alias: str, args: list[str] | None = None, timeout_seconds: int = 30, dry_run: bool = True) -> dict[str, Any]:
        self._ensure_alive()
        alias = validate_powershell_alias(command_alias, args or (), DEFAULT_ALLOWED_PS_ALIASES)
        timeout = min(max(1, timeout_seconds), 30)
        preview = f"[DRY-RUN] Run PowerShell alias '{alias}' (shell=False, timeout={timeout}s)"
        self.calls.append({"op": "run_ps_alias", "command_alias": alias, "args": list(args or []), "dry_run": dry_run})
        return {"request_id": f"mem_{uuid4().hex[:8]}", "action_type": "pc_powershell_run",
                "status": "dry_run" if dry_run else "ok", "dry_run_preview": preview,
                "stdout": "" if dry_run else f"Simulated output for '{alias}'", "mode": "in_memory_fallback"}

    async def kill(self, reason: str = "Emergency /pc stop", triggered_by: str = "telegram_admin") -> dict[str, Any]:
        self.killed = True
        self.calls.append({"op": "kill", "reason": reason, "triggered_by": triggered_by})
        return {"status": "killed", "killed": True, "reason": reason, "triggered_by": triggered_by}


class PCBridgeClient:
    """Async httpx client signing every request to Local PC Ops Bridge with HMAC-SHA256."""

    def __init__(self, base_url: str, secret: str, timeout_seconds: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.secret = secret
        self.timeout_seconds = timeout_seconds

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        ts = str(int(time.time()))
        headers = {
            "X-PC-Bridge-Timestamp": ts,
            "X-PC-Bridge-Signature": compute_bridge_hmac(self.secret, ts, body),
        }
        if payload is not None:
            headers["Content-Type"] = "application/json"
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.request(method, f"{self.base_url}{path}", content=body or None, headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def get_stats(self) -> dict[str, Any]:
        return await self._request("GET", "/pc/stats")

    async def list_files(self, root_path: str, pattern: str = "*", max_entries: int = 100) -> dict[str, Any]:
        return await self._request("POST", "/pc/files/list", {"root_path": root_path, "pattern": pattern, "max_entries": max_entries})

    async def move_file(self, source_path: str, dest_path: str, dry_run: bool = True) -> dict[str, Any]:
        return await self._request("POST", "/pc/files/move", {"source_path": source_path, "dest_path": dest_path, "dry_run": dry_run})

    async def launch_app(self, app_name: str, args: list[str] | None = None, dry_run: bool = True) -> dict[str, Any]:
        return await self._request("POST", "/pc/apps/launch", {"app_name": app_name, "args": args or [], "dry_run": dry_run})

    async def run_ps_alias(self, command_alias: str, args: list[str] | None = None, timeout_seconds: int = 30, dry_run: bool = True) -> dict[str, Any]:
        return await self._request("POST", "/pc/powershell/run", {"command_alias": command_alias, "args": args or [], "timeout_seconds": timeout_seconds, "dry_run": dry_run})

    async def kill(self, reason: str = "Emergency /pc stop", triggered_by: str = "telegram_admin") -> dict[str, Any]:
        return await self._request("POST", "/pc/kill", {"reason": reason, "triggered_by": triggered_by})


def get_pc_bridge_client() -> PCBridgeClientProtocol:
    """Resolve live HMAC PCBridgeClient when enabled+configured, else offline InMemoryPCBridgeClient."""
    cfg = get_mcp_server_settings()
    if cfg.pc_bridge_enabled and cfg.pc_bridge_secret:
        return PCBridgeClient(cfg.pc_bridge_url, cfg.pc_bridge_secret, cfg.pc_bridge_timeout_seconds)
    return InMemoryPCBridgeClient()


async def pc_system_stats(*, client: PCBridgeClientProtocol | None = None) -> dict[str, Any]:
    """Read-Only tool: fetch CPU, RAM, disk free space, and top processes from the local PC."""
    return await (client or get_pc_bridge_client()).get_stats()


async def pc_list_files(
    root_path: str, pattern: str = "*", max_entries: int = 100, *, client: PCBridgeClientProtocol | None = None
) -> dict[str, Any]:
    """Read-Only tool: list files inside an allowlisted local directory."""
    return await (client or get_pc_bridge_client()).list_files(root_path, pattern=pattern, max_entries=max_entries)


async def pc_move_or_organize_files(
    source_path: str, dest_path: str, dry_run: bool = True, *, client: PCBridgeClientProtocol | None = None
) -> dict[str, Any]:
    """MEDIUM HITL tool: preview or move a file between allowlisted local directories."""
    res = await (client or get_pc_bridge_client()).move_file(source_path, dest_path, dry_run=dry_run)
    return {**res, "hitl_policy": PC_BRIDGE_HITL_POLICIES["pc_move_or_organize_files"]}


async def pc_launch_app(
    app_name: str, args: list[str] | None = None, dry_run: bool = True, *, client: PCBridgeClientProtocol | None = None
) -> dict[str, Any]:
    """MEDIUM HITL tool: preview or launch an allowlisted Windows desktop app."""
    res = await (client or get_pc_bridge_client()).launch_app(app_name, args=args, dry_run=dry_run)
    return {**res, "hitl_policy": PC_BRIDGE_HITL_POLICIES["pc_launch_app"]}


async def pc_run_powershell_alias(
    command_alias: str, args: list[str] | None = None, timeout_seconds: int = 30, dry_run: bool = True, *, client: PCBridgeClientProtocol | None = None,
) -> dict[str, Any]:
    """CRITICAL HITL tool: preview or execute a governed PowerShell alias (never arbitrary shell)."""
    res = await (client or get_pc_bridge_client()).run_ps_alias(command_alias, args=args, timeout_seconds=timeout_seconds, dry_run=dry_run)
    return {**res, "requires_hitl": True, "hitl_policy": PC_BRIDGE_HITL_POLICIES["pc_run_powershell_alias"]}

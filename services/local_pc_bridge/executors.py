"""Safe, governed executors for Local PC Ops Bridge (Phase 18 — Layer 1)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

from services.local_pc_bridge.config import resolve_app_executable
from services.local_pc_bridge.security_guard import (
    validate_path_in_allowlist,
    validate_powershell_alias,
    validate_safe_arg,
)
from services.ops_agent_service.guardrails import mask_pii_and_secrets
from shared.schemas_phase18 import (
    PCAppLaunchRequest,
    PCExecutionResult,
    PCFileListRequest,
    PCFileMoveRequest,
    PCFileReadRequest,
    PCPowerShellRequest,
    PCSystemStats,
)

MAX_READ_BYTES = 65536


def _new_req_id() -> str:
    return f"pcb_{uuid4().hex[:10]}"


def list_files(req: PCFileListRequest, allowed_roots: Sequence[str | Path]) -> PCExecutionResult:
    """List files inside an allowlisted root directory without exposing denied items."""
    root = validate_path_in_allowlist(req.root_path, allowed_roots)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory not found: '{root}'.")
    if ".." in req.pattern or "/" in req.pattern or "\\" in req.pattern:
        raise PermissionError("Glob pattern cannot contain path separators or traversal.")
    entries: list[dict[str, Any]] = []
    for item in sorted(root.glob(req.pattern), key=lambda p: p.name.lower()):
        if len(entries) >= req.max_entries:
            break
        try:
            validate_path_in_allowlist(item, allowed_roots)
        except (PermissionError, ValueError):
            continue
        stat = item.stat()
        entries.append(
            {"name": item.name, "path": str(item), "is_dir": item.is_dir(), "size_bytes": stat.st_size}
        )
    return PCExecutionResult(
        request_id=_new_req_id(),
        action_type="pc_list_files",
        status="ok",
        stdout=json.dumps({"root": str(root), "count": len(entries), "entries": entries}, ensure_ascii=False),
    )


def read_text_file(req: PCFileReadRequest, allowed_roots: Sequence[str | Path]) -> PCExecutionResult:
    """Read up to 64KB of UTF-8 text from an allowlisted file with PII/secret masking."""
    target = validate_path_in_allowlist(req.file_path, allowed_roots)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found: '{target}'.")
    cap = min(req.max_bytes, MAX_READ_BYTES)
    with target.open("rb") as fh:
        raw_bytes = fh.read(cap)
    text = raw_bytes.decode("utf-8", errors="replace")
    masked, entities = mask_pii_and_secrets(text)
    stderr = f"masked_entities={','.join(entities)}" if entities else ""
    return PCExecutionResult(
        request_id=_new_req_id(),
        action_type="pc_read_file",
        status="ok",
        stdout=masked,
        stderr=stderr,
    )


def move_file(req: PCFileMoveRequest, allowed_roots: Sequence[str | Path]) -> PCExecutionResult:
    """Move a file between allowlisted roots; defaults to dry-run preview."""
    src = validate_path_in_allowlist(req.source_path, allowed_roots)
    dst = validate_path_in_allowlist(req.dest_path, allowed_roots)
    preview = f"[DRY-RUN] Move '{src}' -> '{dst}'"
    if req.dry_run:
        return PCExecutionResult(
            request_id=_new_req_id(),
            action_type="pc_file_organize",
            status="dry_run",
            dry_run_preview=preview,
        )
    if not src.exists():
        raise FileNotFoundError(f"Source file not found: '{src}'.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return PCExecutionResult(
        request_id=_new_req_id(),
        action_type="pc_file_organize",
        status="ok",
        stdout=f"Moved '{src}' -> '{dst}'",
        dry_run_preview=preview,
    )


def launch_app(req: PCAppLaunchRequest, allowed_apps: Mapping[str, str]) -> PCExecutionResult:
    """Launch a strictly allowlisted desktop application with shell=False."""
    app_key = req.app_name.strip().lower()
    if app_key not in allowed_apps:
        raise PermissionError(f"App '{app_key}' is not in PC_ALLOWED_APPS.")
    safe_args = [validate_safe_arg(arg) for arg in req.args]
    executable = resolve_app_executable(app_key, allowed_apps[app_key])
    preview = f"[DRY-RUN] Launch '{app_key}' ({executable}) args={safe_args}"
    if req.dry_run:
        return PCExecutionResult(
            request_id=_new_req_id(),
            action_type="pc_app_launch",
            status="dry_run",
            dry_run_preview=preview,
        )
    proc = subprocess.Popen([executable, *safe_args], shell=False)
    return PCExecutionResult(
        request_id=_new_req_id(),
        action_type="pc_app_launch",
        status="ok",
        stdout=f"Launched '{app_key}' (pid={proc.pid})",
        dry_run_preview=preview,
    )


def run_ps_alias(
    req: PCPowerShellRequest, allowed_aliases: Mapping[str, Sequence[str]]
) -> PCExecutionResult:
    """Execute a governed PowerShell command alias with shell=False and timeout<=30s."""
    alias = validate_powershell_alias(req.command_alias, req.args, allowed_aliases)
    cmd = [*allowed_aliases[alias], *req.args]
    timeout = min(max(1, req.timeout_seconds), 30)
    preview = f"[DRY-RUN] Run alias '{alias}' (shell=False, timeout={timeout}s): {list(allowed_aliases[alias])}"
    if req.dry_run:
        return PCExecutionResult(
            request_id=_new_req_id(),
            action_type="pc_powershell_run",
            status="dry_run",
            dry_run_preview=preview,
        )
    proc = subprocess.run(cmd, capture_output=True, text=True, shell=False, timeout=timeout, check=False)
    masked_out, _ = mask_pii_and_secrets(proc.stdout or "")
    masked_err, _ = mask_pii_and_secrets(proc.stderr or "")
    return PCExecutionResult(
        request_id=_new_req_id(),
        action_type="pc_powershell_run",
        status="ok" if proc.returncode == 0 else "error",
        stdout=masked_out,
        stderr=masked_err,
        dry_run_preview=preview,
    )


def get_system_stats() -> PCSystemStats:
    """Collect host CPU/RAM/Disk/Top-Processes with safe stdlib fallback if psutil is absent."""
    disk_target = Path.home().anchor or str(Path.cwd())
    disk_free_gb = round(shutil.disk_usage(disk_target).free / (1024**3), 2)
    try:
        import psutil  # type: ignore[import-untyped]

        cpu = float(psutil.cpu_percent(interval=0.1))
        ram = float(psutil.virtual_memory().percent)
        procs: list[dict[str, Any]] = []
        for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            info = proc.info
            procs.append(
                {
                    "pid": info.get("pid"),
                    "name": info.get("name") or "unknown",
                    "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 2),
                    "memory_percent": round(float(info.get("memory_percent") or 0.0), 2),
                }
            )
        procs.sort(key=lambda item: (item["cpu_percent"], item["memory_percent"]), reverse=True)
        return PCSystemStats(
            cpu_percent=round(min(100.0, max(0.0, cpu)), 2),
            ram_percent=round(min(100.0, max(0.0, ram)), 2),
            disk_free_gb=disk_free_gb,
            top_processes=procs[:5],
        )
    except Exception:
        return PCSystemStats(
            cpu_percent=0.0,
            ram_percent=0.0,
            disk_free_gb=disk_free_gb,
            top_processes=[{"pid": os.getpid(), "name": "python", "cpu_percent": 0.0}],
        )

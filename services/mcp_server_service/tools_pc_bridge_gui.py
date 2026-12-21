"""Phase 22: MCP Gateway tools & HMAC/In-Memory clients for Local PC Bridge Layer 2 (GUI)."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Protocol

import httpx

from services.local_pc_bridge.config import PCBridgeSettings
from services.local_pc_bridge.gui_executors import capture_screen, execute_gui_action, list_windows
from services.local_pc_bridge.gui_guard import validate_gui_window
from services.local_pc_bridge.security_guard import compute_bridge_hmac
from services.mcp_server_service.config import get_mcp_server_settings
from shared.rbac import Role, parse_role
from shared.schemas_phase22 import PCGuiActionRequest, PCScreenCaptureRequest

PC_BRIDGE_GUI_HITL_POLICIES: dict[str, dict[str, Any]] = {
    "pc_gui_action": {
        "action_type": "pc_gui_action",
        "risk_level": "CRITICAL",
        "ttl_seconds": 600,
        "allow_auto_approve": False,
    },
}


def _gui_settings() -> PCBridgeSettings:
    raw_windows = os.getenv("PC_ALLOWED_GUI_WINDOWS")
    kwargs: dict[str, Any] = {"pc_gui_offline_mock": True}
    if raw_windows is not None:
        kwargs["pc_allowed_gui_windows"] = raw_windows
    return PCBridgeSettings(**kwargs)


class PCBridgeGuiClientProtocol(Protocol):
    async def list_windows(self) -> list[dict[str, Any]]: ...
    async def capture_screen(self, request: PCScreenCaptureRequest) -> dict[str, Any]: ...
    async def gui_action(self, request: PCGuiActionRequest) -> dict[str, Any]: ...


class InMemoryPCBridgeGuiClient:
    """Offline deterministic Layer 2 GUI client honoring Hard Deny-List, PII redaction, and Kill Switch."""

    def __init__(self, cfg: PCBridgeSettings | None = None) -> None:
        self.cfg = cfg or _gui_settings()
        self.killed = False
        self.calls: list[dict[str, Any]] = []

    def _ensure_alive(self) -> None:
        if self.killed:
            raise RuntimeError("Local PC Bridge locked by Kill Switch (503).")

    async def list_windows(self) -> list[dict[str, Any]]:
        self._ensure_alive()
        self.calls.append({"op": "list_windows"})
        return [w.model_dump(mode="json") for w in list_windows(self.cfg.parsed_allowed_gui_windows(), offline_mock=True)]

    async def capture_screen(self, request: PCScreenCaptureRequest) -> dict[str, Any]:
        self._ensure_alive()
        if request.window_title:
            allowed, reason = validate_gui_window(request.window_title, self.cfg.parsed_allowed_gui_windows())
            if not allowed:
                raise PermissionError(reason)
        self.calls.append({"op": "capture_screen", "window_title": request.window_title, "dry_run": request.dry_run})
        return {**capture_screen(request, self.cfg).model_dump(mode="json"), "mode": "in_memory_fallback"}

    async def gui_action(self, request: PCGuiActionRequest) -> dict[str, Any]:
        self._ensure_alive()
        allowed, reason = validate_gui_window(request.window_title, self.cfg.parsed_allowed_gui_windows())
        if not allowed:
            raise PermissionError(reason)
        self.calls.append({"op": "gui_action", "action_type": request.action_type, "window_title": request.window_title, "dry_run": request.dry_run})
        return {**execute_gui_action(request, self.cfg).model_dump(mode="json"), "mode": "in_memory_fallback"}


class PCBridgeGuiClient:
    """Async httpx client signing Layer 2 GUI requests to 127.0.0.1:8787 with HMAC-SHA256."""

    def __init__(self, base_url: str, secret: str, timeout_seconds: float = 10.0) -> None:
        self.base_url, self.secret, self.timeout_seconds = base_url.rstrip("/"), secret, timeout_seconds

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        ts = str(int(time.time()))
        headers = {"X-PC-Bridge-Timestamp": ts, "X-PC-Bridge-Signature": compute_bridge_hmac(self.secret, ts, body)}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.request(method, f"{self.base_url}{path}", content=body or None, headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def list_windows(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/pc/gui/windows")

    async def capture_screen(self, request: PCScreenCaptureRequest) -> dict[str, Any]:
        return await self._request("POST", "/pc/gui/screen", request.model_dump(mode="json"))

    async def gui_action(self, request: PCGuiActionRequest) -> dict[str, Any]:
        return await self._request("POST", "/pc/gui/action", request.model_dump(mode="json"))


def get_pc_gui_client() -> PCBridgeGuiClientProtocol:
    cfg = get_mcp_server_settings()
    if cfg.pc_bridge_enabled and cfg.pc_bridge_secret:
        return PCBridgeGuiClient(cfg.pc_bridge_url, cfg.pc_bridge_secret, cfg.pc_bridge_timeout_seconds)
    return InMemoryPCBridgeGuiClient()


async def pc_list_windows(*, client: PCBridgeGuiClientProtocol | None = None) -> dict[str, Any]:
    """Read-Only tool: list open desktop windows annotated with allowlist/hard-deny status."""
    windows = await (client or get_pc_gui_client()).list_windows()
    return {"count": len(windows), "windows": windows}


async def pc_capture_screen(
    window_title: str | None = None, max_width: int = 1280, max_height: int = 720,
    redact_pii: bool = True, dry_run: bool = True, *, client: PCBridgeGuiClientProtocol | None = None,
) -> dict[str, Any]:
    """Developer/Admin tool: bounded-resolution screenshot metadata/OCR with PII redaction."""
    req = PCScreenCaptureRequest(window_title=window_title, max_width=max_width, max_height=max_height, redact_pii=redact_pii, dry_run=dry_run)
    return await (client or get_pc_gui_client()).capture_screen(req)


async def pc_gui_action(
    action_type: str, window_title: str, x: int | None = None, y: int | None = None,
    text: str | None = None, button: str = "left", dry_run: bool = True,
    hitl_approval_id: str | None = None, ledger_signature: str | None = None,
    caller_role: str | None = None, *, client: PCBridgeGuiClientProtocol | None = None,
) -> dict[str, Any]:
    """CRITICAL HITL admin-only tool: focus/click/type on an allowlisted window (Hard Deny-List first)."""
    if caller_role is not None and parse_role(caller_role, default=Role.VIEWER) is not Role.ADMIN:
        raise PermissionError("MCP tool 'pc_gui_action' requires 'admin' role.")
    req = PCGuiActionRequest(
        action_type=action_type, window_title=window_title, x=x, y=y, text=text,
        button=button, dry_run=dry_run, hitl_approval_id=hitl_approval_id, ledger_signature=ledger_signature,
    )
    res = await (client or get_pc_gui_client()).gui_action(req)
    return {**res, "requires_hitl": True, "hitl_policy": PC_BRIDGE_GUI_HITL_POLICIES["pc_gui_action"]}

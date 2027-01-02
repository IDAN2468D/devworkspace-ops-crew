"""FastAPI application for the Zero-Trust Local PC Ops Bridge (Phase 18)."""

from __future__ import annotations

import platform
import socket
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from services.local_pc_bridge.autopilot_router import router as autopilot_router
from services.local_pc_bridge.clipboard_router import router as clipboard_router
from services.local_pc_bridge.config import (
    PCBridgeSettings,
    get_pc_bridge_settings,
    validate_bind_host,
)
from services.local_pc_bridge.dev_doctor_router import router as dev_doctor_router
from services.local_pc_bridge.executors import (
    get_system_stats,
    launch_app,
    list_files,
    move_file,
    read_text_file,
    run_ps_alias,
)
from services.local_pc_bridge.file_relay_router import router as file_relay_router
from services.local_pc_bridge.focus_guard_router import router as focus_guard_router
from services.local_pc_bridge.gui_executors import capture_screen, execute_gui_action, list_windows
from services.local_pc_bridge.health_watchdog_router import router as health_watchdog_router
from services.local_pc_bridge.security_guard import KillSwitchState, verify_bridge_hmac
from services.local_pc_bridge.shelter_router import router as shelter_router
from shared import schemas_phase18 as s18
from shared import schemas_phase22 as s22

HMAC_TIMESTAMP_HEADER = "X-PC-Bridge-Timestamp"
HMAC_SIGNATURE_HEADER = "X-PC-Bridge-Signature"


def _handle_exec_error(exc: Exception) -> None:
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, FileNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail=str(exc)) from exc


def create_app(
    settings: PCBridgeSettings | None = None,
    kill_switch: KillSwitchState | None = None,
) -> FastAPI:
    """Create a loopback-only Local PC Ops Bridge FastAPI app."""
    cfg = settings or get_pc_bridge_settings()
    validate_bind_host(cfg.pc_bridge_host)
    ks = kill_switch or KillSwitchState()

    bridge_app = FastAPI(
        title="DevWorkspace Local PC Ops Bridge",
        version="1.0.0",
        description="Zero-Trust Windows Local PC Bridge (127.0.0.1 only, HMAC, Allowlists, Kill Switch)",
    )
    bridge_app.state.settings = cfg
    bridge_app.state.kill_switch = ks

    @bridge_app.middleware("http")
    async def zero_trust_guard(request: Request, call_next: Any):
        if request.url.path == "/health":
            return await call_next(request)
        body = await request.body()
        ok, reason = verify_bridge_hmac(
            secret=cfg.pc_bridge_secret,
            timestamp_str=request.headers.get(HMAC_TIMESTAMP_HEADER),
            body_bytes=body,
            signature=request.headers.get(HMAC_SIGNATURE_HEADER),
            max_skew_seconds=cfg.pc_bridge_hmac_window_seconds,
        )
        if not ok:
            return JSONResponse(status_code=401, content={"detail": f"HMAC rejected: {reason}"})
        if ks.killed:
            return JSONResponse(
                status_code=503,
                content={"detail": "Local PC Bridge locked by Kill Switch.", "kill_switch": ks.snapshot()},
            )
        return await call_next(request)

    @bridge_app.get("/health", response_model=s18.PCBridgeHealth)
    def health() -> s18.PCBridgeHealth:
        return s18.PCBridgeHealth(
            status="killed" if ks.killed else "ok",
            hostname=socket.gethostname(),
            os_version=platform.platform(),
            killed=ks.killed,
            allowed_roots=[str(p) for p in cfg.parsed_allowed_roots()],
            allowed_apps=list(cfg.parsed_allowed_apps().keys()),
        )

    @bridge_app.get("/pc/stats", response_model=s18.PCSystemStats)
    def pc_stats() -> s18.PCSystemStats:
        return get_system_stats()

    @bridge_app.post("/pc/files/list", response_model=s18.PCExecutionResult)
    def pc_files_list(req: s18.PCFileListRequest) -> s18.PCExecutionResult:
        try:
            return list_files(req, cfg.parsed_allowed_roots())
        except Exception as exc:
            _handle_exec_error(exc)
            raise

    @bridge_app.post("/pc/files/read", response_model=s18.PCExecutionResult)
    def pc_files_read(req: s18.PCFileReadRequest) -> s18.PCExecutionResult:
        try:
            return read_text_file(req, cfg.parsed_allowed_roots())
        except Exception as exc:
            _handle_exec_error(exc)
            raise

    @bridge_app.post("/pc/files/move", response_model=s18.PCExecutionResult)
    def pc_files_move(req: s18.PCFileMoveRequest) -> s18.PCExecutionResult:
        try:
            return move_file(req, cfg.parsed_allowed_roots())
        except Exception as exc:
            _handle_exec_error(exc)
            raise

    @bridge_app.post("/pc/apps/launch", response_model=s18.PCExecutionResult)
    def pc_apps_launch(req: s18.PCAppLaunchRequest) -> s18.PCExecutionResult:
        try:
            return launch_app(req, cfg.parsed_allowed_apps())
        except Exception as exc:
            _handle_exec_error(exc)
            raise

    @bridge_app.post("/pc/powershell/run", response_model=s18.PCExecutionResult)
    def pc_powershell_run(req: s18.PCPowerShellRequest) -> s18.PCExecutionResult:
        try:
            return run_ps_alias(req, cfg.parsed_allowed_ps_aliases())
        except Exception as exc:
            _handle_exec_error(exc)
            raise

    @bridge_app.post("/pc/kill")
    def pc_kill(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        reason = str(payload.get("reason") or "Emergency /pc stop")
        triggered_by = str(payload.get("triggered_by") or "telegram_admin")
        snap = ks.activate(reason=reason, triggered_by=triggered_by)
        return {"status": "killed", **snap}

    @bridge_app.get("/pc/gui/windows", response_model=list[s22.PCWindowInfo])
    def pc_gui_windows() -> list[s22.PCWindowInfo]:
        return list_windows(cfg.parsed_allowed_gui_windows(), offline_mock=cfg.pc_gui_offline_mock)

    @bridge_app.post("/pc/gui/screen", response_model=s22.PCScreenCaptureResult)
    def pc_gui_screen(req: s22.PCScreenCaptureRequest = Body(default_factory=s22.PCScreenCaptureRequest)) -> s22.PCScreenCaptureResult:
        try:
            return capture_screen(req, cfg)
        except Exception as exc:
            _handle_exec_error(exc)
            raise

    @bridge_app.post("/pc/gui/action", response_model=s22.PCGuiActionResult)
    def pc_gui_action(req: s22.PCGuiActionRequest) -> s22.PCGuiActionResult:
        try:
            return execute_gui_action(req, cfg)
        except Exception as exc:
            _handle_exec_error(exc)
            raise

    bridge_app.include_router(clipboard_router)
    bridge_app.include_router(file_relay_router)
    bridge_app.include_router(health_watchdog_router)
    bridge_app.include_router(focus_guard_router)
    bridge_app.include_router(dev_doctor_router)
    bridge_app.include_router(autopilot_router)
    bridge_app.include_router(shelter_router)
    return bridge_app


app = create_app()


def run() -> None:
    """Start Uvicorn bound strictly to 127.0.0.1."""
    import uvicorn

    cfg = get_pc_bridge_settings()
    host = validate_bind_host(cfg.pc_bridge_host)
    uvicorn.run(app, host=host, port=cfg.pc_bridge_port)


if __name__ == "__main__":
    run()

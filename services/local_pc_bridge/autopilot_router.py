"""Loopback-only HMAC-protected FastAPI router for POST /pc/autopilot/run-plan."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from services.local_pc_bridge.autopilot_actions_v2 import UnsafeUrlError
from services.local_pc_bridge.autopilot_executors import AutopilotAbortedError, run_autopilot_plan
from services.local_pc_bridge.config import get_pc_bridge_settings
from services.local_pc_bridge.vision_locator import VisionConfidenceError
from shared.schemas_phase36_autopilot import AutopilotRunRequest, AutopilotRunResult

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/pc/autopilot", tags=["pc-autopilot"])


@router.post("/run-plan", response_model=AutopilotRunResult)
def pc_autopilot_run_plan(
    request: Request,
    payload: dict[str, Any] = Body(default_factory=dict),
) -> AutopilotRunResult | JSONResponse:
    """Execute or dry-run a bounded Desktop Autopilot plan (HMAC + Kill Switch protected)."""
    ks = getattr(request.app.state, "kill_switch", None)
    if ks is not None and ks.killed:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Local PC Bridge locked by Kill Switch.",
                "status": "killed",
                "kill_switch": ks.snapshot(),
            },
        )
    try:
        req = AutopilotRunRequest.model_validate(payload)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cfg = getattr(request.app.state, "settings", None) or get_pc_bridge_settings()
    try:
        return run_autopilot_plan(req, cfg, kill_switch=ks)
    except VisionConfidenceError as exc:
        logger.warning("Autopilot vision low confidence (422): %s", exc)
        return JSONResponse(
            status_code=422,
            content={"error": "VISION_LOW_CONFIDENCE", "detail": str(exc), "confidence": exc.confidence},
        )
    except UnsafeUrlError as exc:
        logger.warning("Autopilot unsafe URL (%s): %s", exc.status_code, exc)
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.code, "detail": str(exc)},
        )
    except AutopilotAbortedError as exc:
        logger.warning("Autopilot aborted (403): %s", exc)
        res = exc.result
        return JSONResponse(
            status_code=403,
            content={
                "detail": str(exc),
                "status": "aborted",
                "aborted_step": res.aborted_step if res else None,
                "blocked_reason": res.blocked_reason if res else None,
                "steps_completed": res.steps_completed if res else 0,
            },
        )
    except PermissionError as exc:
        logger.warning("Autopilot permission denied (403): %s", exc)
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.warning("Autopilot runtime error (503): %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc

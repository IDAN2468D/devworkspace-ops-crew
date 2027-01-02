"""FastAPI router for GET /api/v1/lifeops/shelters (Phase 45 oref-alerts-v2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from services.israel_lifeops_service.config import IsraelLifeOpsSettings
from services.israel_lifeops_service.shelters_il import ShelterLookupError, lookup_shelters
from services.israel_lifeops_service.shelters_national import query_national_shelters
from shared.schemas_phase45_oref import SAFETY_DISCLAIMER


def create_shelters_router(cfg: IsraelLifeOpsSettings) -> APIRouter:
    """Create read-only public shelters router backed by data.gov.il allowlist & fallback."""
    router = APIRouter(prefix="/api/v1/lifeops", tags=["lifeops-shelters"])

    @router.get("/shelters/national")
    def get_national_shelters(
        city: str | None = Query(default=None, max_length=80),
        lat: float | None = Query(default=None),
        lng: float | None = Query(default=None),
        limit: int = Query(default=20, ge=1, le=50),
        radius_m: float = Query(default=5000.0, ge=100.0, le=50000.0),
    ) -> Any:
        res = query_national_shelters(city=city, lat=lat, lng=lng, limit=limit, radius_m=radius_m)
        return res if res.get("ok") else JSONResponse(status_code=400, content=res)

    @router.get("/shelters")
    def get_shelters(
        city: str | None = Query(default=None, max_length=80),
        lat: float | None = Query(default=None),
        lng: float | None = Query(default=None),
        limit: int = Query(default=5),
    ) -> Any:
        try:
            resp = lookup_shelters(cfg, city=city, lat=lat, lng=lng, limit=limit)
            return resp.model_dump(mode="json")
        except ShelterLookupError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "ok": False,
                    "error_code": exc.error_code,
                    "message": exc.message,
                    "safety_disclaimer": SAFETY_DISCLAIMER,
                },
            )

    return router

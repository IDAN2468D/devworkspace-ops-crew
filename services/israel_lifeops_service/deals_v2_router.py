"""FastAPI router for Phase 33 Shopping Intelligence endpoints (/api/v1/il/deals/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from services.israel_lifeops_service.config import IsraelLifeOpsSettings
from services.israel_lifeops_service.deals_history import (
    DEFAULT_HISTORY_STORE,
    DealsHistoryStore,
    render_price_history_png,
)
from services.israel_lifeops_service.deals_intelligence import (
    calculate_import_cost_async,
    compare_products,
    extract_product_from_url,
    fetch_hot_deals,
)
from shared.schemas_deals_v2 import DealsCompareRequest, ImportCostRequest


class FromUrlRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


def _tenant(request: Request, explicit: str | None = None) -> str:
    return request.headers.get("x-tenant-id", "").strip() or (explicit or "").strip() or "default"


def create_deals_v2_router(
    cfg: IsraelLifeOpsSettings,
    history_store: DealsHistoryStore | None = None,
) -> APIRouter:
    """Build APIRouter mounting Phase 33 deals intelligence endpoints."""
    router = APIRouter(prefix="/api/v1/il/deals", tags=["deals-v2"])
    h_store = history_store or DEFAULT_HISTORY_STORE

    @router.get("/history")
    def il_deals_history(
        request: Request, query: str, days: int = 30, include_chart: bool = False,
        current_best_ils: float | None = None, tenant_id: str | None = None,
    ) -> dict[str, Any]:
        tenant = _tenant(request, tenant_id)
        summary = h_store.get_price_history(
            query, tenant_id=tenant, days=days, current_best_ils=current_best_ils, include_chart=include_chart,
        )
        return summary.model_dump(mode="json")

    @router.get("/history/chart")
    def il_deals_history_chart(
        request: Request, query: str, days: int = 30, current_best_ils: float | None = None,
        tenant_id: str | None = None,
    ) -> Response:
        tenant = _tenant(request, tenant_id)
        summary = h_store.get_price_history(query, tenant_id=tenant, days=days, current_best_ils=current_best_ils)
        return Response(content=render_price_history_png(summary), media_type="image/png")

    @router.post("/compare")
    async def il_deals_compare(req: DealsCompareRequest, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, req.tenant_id)
        return (await compare_products(req.model_copy(update={"tenant_id": tenant}), cfg)).model_dump(mode="json")

    @router.post("/import")
    async def il_deals_import(req: ImportCostRequest, request: Request) -> dict[str, Any]:
        tenant = _tenant(request, req.tenant_id)
        return (await calculate_import_cost_async(req.model_copy(update={"tenant_id": tenant}), cfg)).model_dump(mode="json")

    @router.get("/hot")
    async def il_deals_hot(category: str = "", limit: int = 5) -> dict[str, Any]:
        deals = await fetch_hot_deals(category=category, limit=limit, cfg=cfg)
        return {
            "ok": True, "category": category, "deals": [d.model_dump(mode="json") for d in deals],
            "count": len(deals), "read_only": True, "auto_purchase": False,
        }

    @router.post("/from-url")
    async def il_deals_from_url(req: FromUrlRequest) -> Any:
        result = await extract_product_from_url(req.url)
        if not result.ok:
            return JSONResponse(status_code=result.status_code, content=result.model_dump(mode="json"))
        return result.model_dump(mode="json")

    return router

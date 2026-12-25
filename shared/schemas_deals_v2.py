"""Phase 33 shared Pydantic schemas for Israel Deals Hunter v2."""

from __future__ import annotations

import ipaddress
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, Field

from shared.schemas_deals_il import is_allowed_deal_url

UNTRUSTED_DEALS_V2_SOURCE = "il_deals_v2"
PriceVerdict = Literal["historic_low", "good_deal", "normal", "inflated"]


def is_safe_store_url(url: str) -> bool:
    """Strict allowlist + anti-SSRF guard rejecting any literal IP or private host."""
    if not is_allowed_deal_url(url) or not (host := (urlsplit(url).hostname or "").strip().lower()):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return host != "localhost" and not host.endswith(".localhost")


def _require_safe_url(value: str) -> str:
    if not is_safe_store_url(value):
        raise ValueError("url must be a safe https:// allowlisted store URL.")
    return value


SafeStoreUrl = Annotated[str, AfterValidator(_require_safe_url)]


class _ReadOnlyModel(BaseModel):
    read_only: Literal[True] = True
    auto_purchase: Literal[False] = False


class PriceHistoryPoint(BaseModel):
    captured_at: str
    store: str
    domain: str
    url: SafeStoreUrl
    total_ils: float = Field(..., ge=0.0, allow_inf_nan=False)


class PriceHistorySummary(_ReadOnlyModel):
    query: str
    tenant_id: str = "default"
    days: int = 30
    points: list[PriceHistoryPoint] = Field(default_factory=list)
    current_best_ils: float | None = None
    min_30d_ils: float | None = None
    max_30d_ils: float | None = None
    avg_30d_ils: float | None = None
    pct_vs_avg: float = 0.0
    verdict: PriceVerdict = "normal"
    verdict_note_he: str = ""
    chart_png_base64: str | None = None


class DealsCompareRequest(BaseModel):
    product_a: str = Field(..., min_length=2, max_length=120)
    product_b: str = Field(..., min_length=2, max_length=120)
    tenant_id: str = "default"
    include_global: bool = True


class DealsCompareSide(BaseModel):
    query: str
    best_ils: float | None = None
    best_store: str | None = None
    best_url: SafeStoreUrl | None = None
    offer_count: int = 0
    mode: str = "offline_fallback"
    specs: list[str] = Field(default_factory=list)
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)


class DealsCompareResponse(_ReadOnlyModel):
    side_a: DealsCompareSide
    side_b: DealsCompareSide
    price_diff_ils: float = 0.0
    winner: Literal["a", "b", "tie"] = "tie"
    recommendation_he: str = ""


class ImportCostRequest(BaseModel):
    query: str = ""
    price_usd: float = Field(..., gt=0.0, allow_inf_nan=False)
    shipping_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    fx_rate: float | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    local_best_ils: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    tenant_id: str = "default"


class ImportCostEstimate(_ReadOnlyModel):
    query: str = ""
    price_usd: float
    shipping_usd: float = 0.0
    fx_rate: float
    vat_applied: bool
    vat_rate: float
    base_ils: float
    shipping_ils: float
    vat_ils: float
    landed_ils: float
    local_best_ils: float | None = None
    savings_ils: float = 0.0
    recommendation: Literal["import", "buy_local", "tie"] = "tie"
    note_he: str = ""


class HotDealItem(BaseModel):
    category: str
    title: str
    store: str
    domain: str
    url: SafeStoreUrl
    total_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    discount_pct: float = 0.0
    in_stock: bool = True
    back_in_stock: bool = False
    untrusted_snippet: str = ""


class LinkExtractResult(_ReadOnlyModel):
    ok: bool = True
    url: str
    domain: str = ""
    store: str = ""
    extracted_query: str = ""
    untrusted_snippet: str = ""
    error_code: str | None = None
    status_code: int = 200

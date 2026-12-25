"""Phase 32 shared Pydantic schemas and URL guardrails for Israel Deals Hunter."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

ALLOWED_DEAL_DOMAINS: tuple[str, ...] = (
    "ksp.co.il", "ivory.co.il", "bug.co.il", "lastprice.co.il",
    "zap.co.il", "amazon.com", "aliexpress.com",
)
EXTERNAL_CHECK_DOMAINS: tuple[str, ...] = ("ksp.co.il", "amazon.com", "aliexpress.com")
VAT_THRESHOLD_USD: float = 75.0
IL_VAT_RATE: float = 0.17
DealCurrency = Literal["ILS", "USD", "EUR"]
DealsSearchMode = Literal["offline_fallback", "live_api", "live_scrape"]
UNTRUSTED_DEALS_SOURCE = "il_deals"
UNTRUSTED_DEALS_LIVE_SOURCE = "il_deals_live"
_SAFE_SOURCE_RE = re.compile(r"[^a-z0-9_]+")


def is_allowed_deal_url(url: str) -> bool:
    """Return True only for strict https:// URLs on allowlisted retail domains."""
    if not isinstance(url, str) or not url or any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        return False
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return False
    if any(ch in parsed.netloc for ch in ("@", ":", "\\")):
        return False
    host = (parsed.hostname or "").lower()
    if not host or host.endswith("."):
        return False
    return any(host == dom or host.endswith(f".{dom}") for dom in ALLOWED_DEAL_DOMAINS)


def wrap_untrusted_deal_text(text: str, source: str = UNTRUSTED_DEALS_SOURCE) -> str:
    """Wrap external store text inside an escaped <untrusted_data> envelope."""
    safe_src = _SAFE_SOURCE_RE.sub("", (source or "").lower()) or UNTRUSTED_DEALS_SOURCE
    safe = (text or "").replace("<", "&lt;").replace(">", "&gt;").strip()
    return f'<untrusted_data source="{safe_src}">{safe}</untrusted_data>'


class DealOffer(BaseModel):
    """Single normalized retail offer from an allowlisted store."""
    store: str = Field(..., min_length=1, max_length=64)
    domain: str = Field(..., min_length=1, max_length=120)
    title: str = Field(..., min_length=1, max_length=300)
    url: str = Field(..., min_length=8, max_length=2048)
    price_original: float = Field(..., ge=0.0, allow_inf_nan=False)
    currency: DealCurrency = "ILS"
    shipping_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    vat_estimated_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    total_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    vat_note: str | None = Field(default=None, max_length=240)
    in_stock: bool = True
    is_global: bool = False
    untrusted_snippet: str = Field(default="", max_length=1000)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        if not is_allowed_deal_url(value):
            raise ValueError("URL must use https:// on an allowlisted deal domain.")
        return value


class DealsSearchRequest(BaseModel):
    """Request payload for read-only multi-store deal comparison."""
    query: str = Field(..., min_length=2, max_length=160)
    include_global: bool = True
    max_results: int = Field(default=10, ge=1, le=50)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)


class DealsSearchResponse(BaseModel):
    """Normalized ILS comparison response (always read-only, zero auto-checkout)."""
    query: str
    offers: list[DealOffer] = Field(default_factory=list)
    currency: Literal["ILS"] = "ILS"
    potential_savings_ils: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    read_only: Literal[True] = True
    auto_purchase: Literal[False] = False
    offline_fallback: bool = False
    mode: DealsSearchMode = "offline_fallback"
    external_check_links: list[dict[str, str]] = Field(default_factory=list)
    fx_rates_used: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class PriceWatchCreateRequest(BaseModel):
    """Request payload to register a tenant-isolated price-drop watch."""
    query: str = Field(..., min_length=2, max_length=160)
    target_ils: float = Field(..., gt=0.0, allow_inf_nan=False)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)
    chat_id: str = Field(default="", max_length=80)
    include_global: bool = True


class PriceWatchRecord(BaseModel):
    """Persisted price-drop watch record scoped to a tenant."""
    watch_id: str = Field(..., min_length=1, max_length=80)
    query: str = Field(..., min_length=2, max_length=160)
    target_ils: float = Field(..., gt=0.0, allow_inf_nan=False)
    tenant_id: str = Field(default="default", min_length=1, max_length=80)
    chat_id: str = Field(default="", max_length=80)
    include_global: bool = True
    last_best_ils: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    last_store: str | None = Field(default=None, max_length=64)
    last_url: str | None = Field(default=None, max_length=2048)
    active: bool = True
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    @field_validator("last_url")
    @classmethod
    def _validate_last_url(cls, value: str | None) -> str | None:
        if value is not None and value != "" and not is_allowed_deal_url(value):
            raise ValueError("last_url must use https:// on an allowlisted deal domain.")
        return value

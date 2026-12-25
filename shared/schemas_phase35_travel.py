"""Phase 35B shared Pydantic schemas for TLV Flight & Trip Deal Radar (#41, MCP #79)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TravelSeason = Literal["spring", "summer", "autumn", "winter"]
ALLOWED_BOOKING_HOSTS: frozenset[str] = frozenset({
    "www.elal.com",
    "www.israir.co.il",
    "www.arkia.co.il",
    "www.skyscanner.co.il",
    "www.google.com",
    "www.booking.com",
    "www.expedia.com",
})


class TLVFlightOffer(BaseModel):
    origin: str = Field(default="TLV", min_length=3, max_length=8)
    destination: str = Field(..., min_length=2, max_length=64)
    airline: str = Field(default="", max_length=80)
    base_usd: float = Field(..., ge=0.0, allow_inf_nan=False)
    baggage_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    fx_rate: float = Field(default=3.70, gt=0.0, allow_inf_nan=False)
    total_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    booking_url: str = ""
    below_target: bool = False
    tenant_id: str = "default"


class TLVSearchRequest(BaseModel):
    destination: str = Field(..., min_length=2, max_length=64)
    origin: str = Field(default="TLV", min_length=3, max_length=8)
    base_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    baggage_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    fx_rate: float = Field(default=3.70, gt=0.0, allow_inf_nan=False)
    target_ils: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


class TLVSearchResponse(BaseModel):
    origin: str = "TLV"
    destination: str
    tenant_id: str = "default"
    base_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    baggage_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    fx_rate: float = Field(default=3.70, gt=0.0, allow_inf_nan=False)
    total_ils: float = Field(..., ge=0.0, allow_inf_nan=False)
    offers: list[TLVFlightOffer] = Field(default_factory=list)
    price_drop_alert: bool = False
    untrusted_source: str = "tlv_travel"
    summary_he: str = ""
    read_only: bool = True
    auto_booking: bool = False


class TLVRouteWatch(BaseModel):
    watch_id: str = ""
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    origin: str = Field(default="TLV", min_length=3, max_length=8)
    destination: str = Field(..., min_length=2, max_length=64)
    target_ils: float = Field(..., gt=0.0, allow_inf_nan=False)
    last_seen_ils: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    price_drop_alert: bool = False
    created_at: str = ""


class TLVPackingListRequest(BaseModel):
    destination: str = Field(..., min_length=2, max_length=64)
    days: int = Field(default=4, ge=1, le=90)
    season: TravelSeason = "summer"
    tenant_id: str = Field(default="default", min_length=1, max_length=64)


class TLVPackingListResponse(BaseModel):
    destination: str
    days: int
    season: TravelSeason
    tenant_id: str = "default"
    items: list[str] = Field(default_factory=list)
    items_he: list[str] = Field(default_factory=list)
    read_only: bool = True
    auto_booking: bool = False


__all__ = [
    "ALLOWED_BOOKING_HOSTS",
    "TLVFlightOffer",
    "TLVPackingListRequest",
    "TLVPackingListResponse",
    "TLVRouteWatch",
    "TLVSearchRequest",
    "TLVSearchResponse",
    "TravelSeason",
]

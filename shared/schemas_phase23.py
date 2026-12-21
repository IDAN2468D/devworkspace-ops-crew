"""Pydantic v2 schemas for Phase 23 — Israel Life-Ops Service (:8013)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ILTransitRequest(BaseModel):
    """Read-only Israeli public transit departure lookup (Israel Railways / GTFS bus)."""

    origin: str = Field(..., min_length=1, max_length=128)
    destination: str = Field(default="", max_length=128)
    line: str | None = Field(default=None, max_length=32)
    mode: Literal["any", "rail", "bus"] = "any"
    limit: int = Field(default=5, ge=1, le=20)


class ILTransitDeparture(BaseModel):
    """Single upcoming rail or bus departure record wrapped with untrusted note."""

    mode: Literal["rail", "bus"]
    line: str
    operator: str
    origin: str
    destination: str
    departure_time: str
    eta_minutes: int = Field(..., ge=0)
    delay_minutes: int = Field(default=0, ge=0)
    platform: str = ""
    untrusted_note: str = ""


class ILPackageTrackRequest(BaseModel):
    """Read-only tracking lookup for Israel Post or local courier shipments."""

    tracking_number: str = Field(..., min_length=4, max_length=64)
    carrier: Literal["auto", "israel_post", "cheetah", "dhl", "fedex", "boxit"] = "auto"


class ILPackageStatus(BaseModel):
    """Normalized read-only shipment tracking state."""

    tracking_number: str
    carrier: str
    status: Literal[
        "in_transit",
        "out_for_delivery",
        "delivered",
        "pending_pickup",
        "customs",
        "unknown",
    ]
    location: str = ""
    last_updated: str = ""
    pickup_code: str = ""
    estimated_delivery: str = ""
    events: list[dict[str, Any]] = Field(default_factory=list)
    untrusted_summary: str = ""


class ILDiningSearchRequest(BaseModel):
    """Read-Only Ontopo restaurant availability lookup (returns booking URL only)."""

    city: str = Field(default="Tel Aviv", min_length=1, max_length=128)
    cuisine: str | None = Field(default=None, max_length=64)
    party_size: int = Field(default=2, ge=1, le=20)
    date: str = Field(default="", max_length=32)
    time: str = Field(default="20:00", max_length=16)
    limit: int = Field(default=5, ge=1, le=20)


class ILGroceryCompareRequest(BaseModel):
    """Read-only Israeli supermarket basket comparison request."""

    items: list[str] = Field(..., min_length=1, max_length=30)
    city: str = Field(default="Rishon LeZion", min_length=1, max_length=128)
    chains: list[str] = Field(default_factory=list, max_length=10)

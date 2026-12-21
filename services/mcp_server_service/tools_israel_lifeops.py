"""Phase 23: Read-Only MCP Gateway tools & HTTP/In-Memory clients for israel_lifeops_service (:8013)."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol

import httpx

from shared.schemas_phase23 import (
    ILDiningSearchRequest,
    ILGroceryCompareRequest,
    ILPackageStatus,
    ILPackageTrackRequest,
    ILTransitDeparture,
    ILTransitRequest,
)


def _wrap_untrusted(content: str, source: str) -> str:
    safe_src = re.sub(r"[^a-zA-Z0-9_.:-]", "_", source) or "israel_lifeops"
    escaped = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", content or "", flags=re.I)
    return f'<untrusted_data source="{safe_src}">\n{escaped}\n</untrusted_data>'


def _detect_carrier(tracking_number: str) -> str:
    tn = tracking_number.strip().upper()
    if tn.endswith("IL") or tn.startswith(("RR", "EE", "LP")):
        return "israel_post"
    if tn.startswith(("CHT", "CH")):
        return "cheetah"
    if tn.startswith("BOX"):
        return "boxit"
    if tn.startswith("1Z") or len(tn) == 10:
        return "dhl"
    return "israel_post"


class IsraelLifeOpsClientProtocol(Protocol):
    async def transit(self, request: ILTransitRequest) -> dict[str, Any]: ...
    async def packages(self, request: ILPackageTrackRequest) -> dict[str, Any]: ...
    async def dining(self, request: ILDiningSearchRequest) -> dict[str, Any]: ...
    async def prices(self, request: ILGroceryCompareRequest) -> dict[str, Any]: ...


class InMemoryIsraelLifeOpsClient:
    """Offline deterministic Read-Only Israel Life-Ops client with <untrusted_data> wrapping."""

    async def transit(self, request: ILTransitRequest) -> dict[str, Any]:
        dest = request.destination or "Tel Aviv Savidor"
        deps = [
            ILTransitDeparture(
                mode="rail" if request.mode in ("any", "rail") else "bus",
                line=request.line or ("IC-142" if request.mode in ("any", "rail") else "270"),
                operator="Israel Railways" if request.mode in ("any", "rail") else "Egged",
                origin=request.origin, destination=dest, departure_time="08:12", eta_minutes=28, delay_minutes=2, platform="2",
                untrusted_note=_wrap_untrusted(f"On-time service from {request.origin} to {dest}", "il_transit"),
            ),
            ILTransitDeparture(
                mode="bus" if request.mode == "bus" else "rail",
                line=request.line or ("270" if request.mode == "bus" else "IC-146"),
                operator="Egged" if request.mode == "bus" else "Israel Railways",
                origin=request.origin, destination=dest, departure_time="08:30", eta_minutes=35, delay_minutes=0, platform="1",
                untrusted_note=_wrap_untrusted("Regular weekday schedule", "il_transit"),
            ),
        ][:request.limit]
        dumped = [d.model_dump(mode="json") for d in deps]
        return {
            "mode": "offline_fallback", "read_only": True, "origin": request.origin, "destination": dest,
            "count": len(dumped), "departures": dumped,
            "untrusted_data": _wrap_untrusted(json.dumps(dumped, ensure_ascii=False), "il_transit"),
        }

    async def packages(self, request: ILPackageTrackRequest) -> dict[str, Any]:
        carrier = _detect_carrier(request.tracking_number) if request.carrier == "auto" else request.carrier
        summary = f"{carrier} shipment {request.tracking_number} at Rishon LeZion sorting center"
        pkg = ILPackageStatus(
            tracking_number=request.tracking_number, carrier=carrier, status="in_transit",
            location="Rishon LeZion Sorting Center", last_updated="2026-12-21T08:00:00Z",
            pickup_code="", estimated_delivery="2026-12-22",
            events=[{"ts": "2026-12-21T08:00:00Z", "status": "in_transit", "detail": "Arrived at regional hub"}],
            untrusted_summary=_wrap_untrusted(summary, "il_packages"),
        )
        dumped = pkg.model_dump(mode="json")
        return {
            "mode": "offline_fallback", "read_only": True, "package": dumped,
            "untrusted_data": _wrap_untrusted(json.dumps(dumped, ensure_ascii=False), "il_packages"),
        }

    async def dining(self, request: ILDiningSearchRequest) -> dict[str, Any]:
        slug = re.sub(r"[^a-z0-9]+", "-", request.city.lower()).strip("-") or "tel-aviv"
        cuisine = request.cuisine or "Mediterranean"
        restaurants = [
            {
                "name": "Bistro HaCarmel", "city": request.city, "cuisine": cuisine,
                "available_slots": [request.time, "20:30"], "party_size": request.party_size,
                "booking_url": f"https://ontopo.co.il/he/il/page/{slug}-bistro-hacarmel",
                "untrusted_summary": _wrap_untrusted("Open seating available — link only (no auto-booking)", "il_dining"),
            }
        ][:request.limit]
        return {
            "mode": "offline_fallback", "read_only": True, "auto_booking": False,
            "city": request.city, "party_size": request.party_size, "time": request.time,
            "count": len(restaurants), "restaurants": restaurants,
            "untrusted_data": _wrap_untrusted(json.dumps(restaurants, ensure_ascii=False), "il_dining"),
        }

    async def prices(self, request: ILGroceryCompareRequest) -> dict[str, Any]:
        chains_list = request.chains or ["Shufersal", "Rami Levy", "Victory"]
        base_prices = {"Shufersal": 12.9, "Rami Levy": 10.4, "Victory": 11.5, "Osher Ad": 10.8}
        rows = []
        for chain in chains_list:
            unit = base_prices.get(chain, 11.9)
            item_prices = {item: round(unit + (idx % 3) * 1.1, 2) for idx, item in enumerate(request.items)}
            rows.append({"chain": chain, "total_ils": round(sum(item_prices.values()), 2), "item_prices": item_prices})
        rows.sort(key=lambda r: r["total_ils"])
        cheapest, most_exp = rows[0], rows[-1]
        savings = round(most_exp["total_ils"] - cheapest["total_ils"], 2)
        return {
            "mode": "offline_fallback", "read_only": True, "city": request.city, "currency": "ILS",
            "cheapest_chain": cheapest["chain"], "cheapest_total_ils": cheapest["total_ils"],
            "potential_savings_ils": savings, "chains": rows,
            "untrusted_data": _wrap_untrusted(json.dumps(rows, ensure_ascii=False), "il_prices"),
        }


class IsraelLifeOpsClient:
    """Async HTTP Read-Only client talking to israel_lifeops_service (:8013)."""

    def __init__(self, base_url: str, timeout_seconds: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = max(0.5, min(float(timeout_seconds), 15.0))

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(f"{self.base_url}{path}", json=payload)
            resp.raise_for_status()
            return resp.json()

    async def transit(self, request: ILTransitRequest) -> dict[str, Any]:
        return await self._post("/api/v1/il/transit", request.model_dump(mode="json"))

    async def packages(self, request: ILPackageTrackRequest) -> dict[str, Any]:
        return await self._post("/api/v1/il/packages", request.model_dump(mode="json"))

    async def dining(self, request: ILDiningSearchRequest) -> dict[str, Any]:
        return await self._post("/api/v1/il/dining", request.model_dump(mode="json"))

    async def prices(self, request: ILGroceryCompareRequest) -> dict[str, Any]:
        return await self._post("/api/v1/il/prices", request.model_dump(mode="json"))


def get_israel_lifeops_client() -> IsraelLifeOpsClientProtocol:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip()
    if enabled and url:
        return IsraelLifeOpsClient(url, timeout_seconds=float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")))
    return InMemoryIsraelLifeOpsClient()


async def il_transit_next_departures(
    origin: str, destination: str = "", line: str | None = None, mode: str = "any", limit: int = 5,
    *, client: IsraelLifeOpsClientProtocol | None = None,
) -> dict[str, Any]:
    """Read-Only tool: next Israel Railways/GTFS bus departures wrapped in <untrusted_data>."""
    return await (client or get_israel_lifeops_client()).transit(ILTransitRequest(origin=origin, destination=destination, line=line, mode=mode, limit=limit))


async def il_track_package(
    tracking_number: str, carrier: str = "auto", *, client: IsraelLifeOpsClientProtocol | None = None,
) -> dict[str, Any]:
    """Read-Only tool: track Israeli postal/courier parcels wrapped in <untrusted_data>."""
    return await (client or get_israel_lifeops_client()).packages(ILPackageTrackRequest(tracking_number=tracking_number, carrier=carrier))


async def il_find_restaurant_tables(
    city: str = "Tel Aviv", cuisine: str | None = None, party_size: int = 2, date: str = "", time: str = "20:00", limit: int = 5,
    *, client: IsraelLifeOpsClientProtocol | None = None,
) -> dict[str, Any]:
    """Read-Only tool: search Ontopo table availability returning https booking URLs only (no auto-booking)."""
    return await (client or get_israel_lifeops_client()).dining(ILDiningSearchRequest(city=city, cuisine=cuisine, party_size=party_size, date=date, time=time, limit=limit))


async def il_compare_grocery_prices(
    items: list[str], city: str = "Rishon LeZion", chains: list[str] | None = None,
    *, client: IsraelLifeOpsClientProtocol | None = None,
) -> dict[str, Any]:
    """Read-Only tool: compare Israeli supermarket basket totals wrapped in <untrusted_data>."""
    return await (client or get_israel_lifeops_client()).prices(ILGroceryCompareRequest(items=items, city=city, chains=chains or []))

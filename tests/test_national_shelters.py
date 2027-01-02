"""Tests for nationwide 14,979-shelter Israeli public shelter dataset and endpoint."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.israel_lifeops_service.config import IsraelLifeOpsSettings
from services.israel_lifeops_service.shelters_national import (
    load_national_shelters,
    query_national_shelters,
)
from services.israel_lifeops_service.shelters_router import create_shelters_router
from services.notification_service.services.oref_v5_live import fetch_and_eval_route


def test_national_dataset_loads_and_covers_all_major_cities() -> None:
    rows = load_national_shelters()
    assert len(rows) > 14_000
    assert all(r["accessible"] in (True, None) for r in rows)
    assert sum(1 for r in rows if r["accessible"] is True) >= 15
    for city in ("תל אביב", "ראשון לציון", "חיפה", "ירושלים", "באר שבע", "אשדוד", "אילת", "קריית שמונה", "שדרות"):
        res = query_national_shelters(city=city, limit=5, radius_m=5000)
        assert res["ok"] is True and res["mode"] == "national_db" and res["count"] == 5
        assert all(s["distance_m"] <= 5000 for s in res["shelters"])


def test_national_shelters_router_and_validation() -> None:
    app = FastAPI()
    app.include_router(create_shelters_router(IsraelLifeOpsSettings()))
    with TestClient(app) as client:
        ok = client.get("/api/v1/lifeops/shelters/national", params={"city": "ראשון לציון", "limit": 5, "radius_m": 5000})
        assert ok.status_code == 200 and ok.json()["count"] == 5 and ok.json()["dataset_total"] > 14_000
        bad = client.get("/api/v1/lifeops/shelters/national", params={"lat": 10.0, "lng": 34.8})
        assert bad.status_code == 400 and bad.json()["error_code"] == "OREF_INVALID_INPUT"


@pytest.mark.asyncio
async def test_route_prefers_national_db_when_available() -> None:
    def _handler(req: httpx.Request) -> httpx.Response:
        if "/shelters/national" in str(req.url):
            return httpx.Response(200, json={"ok": True, "mode": "national_db", "dataset_total": 14979, "shelters": [{"id": "il-1", "name": "רוטשילד 1", "city": "תל אביב", "lat": 32.075, "lng": 34.792, "accessible": False}]})
        return httpx.Response(404)

    res = await fetch_and_eval_route(["0"], lifeops_url="http://lifeops.test", transport=httpx.MockTransport(_handler))
    assert res["ok"] and res["mode"] == "national_db (14979)" and res["shelters"][0]["id"] == "il-1"

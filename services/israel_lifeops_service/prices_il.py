"""Read-Only Israeli supermarket price comparison with offline deterministic fallback."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

import httpx

from services.israel_lifeops_service.config import (
    MAX_HTTP_TIMEOUT_SECONDS,
    IsraelLifeOpsSettings,
    wrap_untrusted_data,
)
from shared.schemas_phase23 import ILGroceryCompareRequest

logger = logging.getLogger(__name__)
DEFAULT_CHAINS: tuple[str, ...] = ("Rami Levy", "Osher Ad", "Yohananof", "Victory", "Shufersal")
_CHAIN_FACTORS: dict[str, float] = {
    "Rami Levy": 0.94,
    "Osher Ad": 0.95,
    "Yohananof": 0.99,
    "Victory": 1.02,
    "Shufersal": 1.07,
}
_BASE_PRICES_ILS: dict[str, float] = {
    "milk": 7.10, "חלב": 7.10,
    "bread": 11.50, "לחם": 11.50,
    "eggs": 14.90, "ביצים": 14.90,
    "cheese": 24.00, "גבינה": 24.00,
    "coffee": 31.90, "קפה": 31.90,
    "oil": 13.50, "שמן": 13.50,
    "sugar": 6.40, "סוכר": 6.40,
    "tomatoes": 8.90, "עגבניות": 8.90,
}


def _base_price_ils(item: str) -> float:
    low = item.strip().lower()
    for key, price in _BASE_PRICES_ILS.items():
        if key in low:
            return price
    seed = int(hashlib.sha256(low.encode()).hexdigest()[:6], 16)
    return round(5.0 + (seed % 3500) / 100.0, 2)


def _fallback_comparison(req: ILGroceryCompareRequest) -> dict[str, Any]:
    selected_chains = [c for c in DEFAULT_CHAINS if not req.chains or any(f.strip().lower() in c.lower() for f in req.chains)]
    if not selected_chains:
        selected_chains = list(DEFAULT_CHAINS)
    clean_items = [it.strip() for it in req.items if it.strip()]
    chains_out: list[dict[str, Any]] = []
    for chain in selected_chains:
        factor = _CHAIN_FACTORS.get(chain, 1.0)
        item_prices = {item: round(_base_price_ils(item) * factor, 2) for item in clean_items}
        chains_out.append({"chain": chain, "total_ils": round(sum(item_prices.values()), 2), "item_prices": item_prices})
    chains_out.sort(key=lambda r: r["total_ils"])
    cheapest = chains_out[0]
    most_expensive = chains_out[-1]
    return {
        "city": req.city,
        "currency": "ILS",
        "cheapest_chain": cheapest["chain"],
        "cheapest_total_ils": cheapest["total_ils"],
        "potential_savings_ils": round(most_expensive["total_ils"] - cheapest["total_ils"], 2),
        "chains": chains_out,
    }


def compare_grocery_prices(req: ILGroceryCompareRequest, cfg: IsraelLifeOpsSettings) -> dict[str, Any]:
    """Compare Israeli supermarket basket prices (Read-Only + offline deterministic fallback)."""
    timeout = min(max(0.5, float(cfg.il_http_timeout_seconds)), MAX_HTTP_TIMEOUT_SECONDS)
    mode_used = "offline_fallback"
    result: dict[str, Any] | None = None

    if not cfg.il_lifeops_offline_fallback and cfg.il_prices_api_url:
        headers = {"Authorization": f"Bearer {cfg.il_prices_api_key}"} if cfg.il_prices_api_key else {}
        try:
            resp = httpx.post(
                f"{cfg.il_prices_api_url.rstrip('/')}/compare",
                json=req.model_dump(mode="json"),
                headers=headers,
                timeout=timeout,
            )
            if resp.status_code == 200:
                body = resp.json()
                if isinstance(body, dict):
                    result = body
                    mode_used = "live_prices"
        except Exception as exc:
            logger.warning("Grocery price live lookup failed (%s); falling back to deterministic mock", exc)

    if result is None:
        result = _fallback_comparison(req)
        mode_used = "offline_fallback"

    return {
        "mode": mode_used,
        "read_only": True,
        **result,
        "untrusted_data": wrap_untrusted_data(json.dumps(result, ensure_ascii=False), "il_prices"),
    }

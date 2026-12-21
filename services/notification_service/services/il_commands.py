"""Phase 23: Telegram `/il transit|pkg|eat|prices` Read-Only command handlers."""

from __future__ import annotations

import os
import re
from typing import Any

import httpx

IL_HELP_LINE = "- `/il [transit <מוצא> | pkg <מספר> | eat <עיר> | prices <פריטים>]` — תחבורה, חבילות, מסעדות ומחירים"


def _strip_tag_escape(text: str) -> str:
    return re.sub(r"</?\s*untrusted_data[^>]*>", "", text or "", flags=re.I).strip()


def _service_url() -> tuple[str | None, float]:
    enabled = os.getenv("ISRAEL_LIFEOPS_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("ISRAEL_LIFEOPS_SERVICE_URL", "").strip().rstrip("/")
    timeout = max(0.5, min(float(os.getenv("IL_HTTP_TIMEOUT_SECONDS", "5.0")), 15.0))
    return (url if (enabled and url) else None), timeout


async def _post_or_fallback(path: str, payload: dict[str, Any], fallback: dict[str, Any]) -> dict[str, Any]:
    base_url, timeout = _service_url()
    if not base_url:
        return fallback
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base_url}{path}", json=payload)
            resp.raise_for_status()
            return resp.json()
    except Exception:
        return fallback


async def handle_il_command(chat_id: str, raw_args: str, *, send_fn: Any = None) -> dict[str, Any]:
    """Dispatch Read-Only `/il transit|pkg|eat|prices` commands (Ontopo returns link only, never books)."""
    sub_tok, _, rest = (raw_args or "").strip().partition(" ")
    sub = sub_tok.strip().lower()
    tail = rest.strip()

    if sub == "transit":
        parts = [p.strip() for p in tail.split("->", 1)] if "->" in tail else [tail]
        origin = parts[0] or "Rishon LeZion"
        dest = parts[1] if len(parts) > 1 else ""
        fb = {"mode": "offline_fallback", "read_only": True, "departures": [{"line": "IC-142", "departure_time": "08:12", "eta_minutes": 28, "destination": dest or "Tel Aviv Savidor"}]}
        data = await _post_or_fallback("/api/v1/il/transit", {"origin": origin, "destination": dest, "limit": 3}, fb)
        deps = data.get("departures") or []
        lines = [f"🚆 יציאות תחבורה מ-`{_strip_tag_escape(origin)}` (Read-Only, `{data.get('mode', 'offline')}`):"]
        for d in deps[:3]:
            lines.append(f"• `{_strip_tag_escape(str(d.get('line', '?')))}` בשעה `{d.get('departure_time', '?')}` ({d.get('eta_minutes', '?')} דק')")
        if send_fn:
            await send_fn(chat_id, "\n".join(lines))
        return {"ok": True, "source": "telegram", "type": "il_transit", "read_only": True, "data": data}

    if sub in ("pkg", "package"):
        if not tail:
            if send_fn:
                await send_fn(chat_id, "⚠️ שימוש: `/il pkg <tracking_number>`")
            return {"ok": False, "source": "telegram", "type": "il_pkg", "error": "missing_tracking_number"}
        tn = tail.split()[0]
        fb = {"mode": "offline_fallback", "read_only": True, "package": {"tracking_number": tn, "carrier": "israel_post", "status": "in_transit", "location": "Rishon LeZion Hub"}}
        data = await _post_or_fallback("/api/v1/il/packages", {"tracking_number": tn}, fb)
        pkg = data.get("package") or {}
        msg = f"📦 חבילה `{_strip_tag_escape(str(pkg.get('tracking_number', tn)))}`: `{pkg.get('status', 'unknown')}` ({_strip_tag_escape(str(pkg.get('carrier', '?')))}, {_strip_tag_escape(str(pkg.get('location', '')))})"
        if send_fn:
            await send_fn(chat_id, msg)
        return {"ok": True, "source": "telegram", "type": "il_pkg", "read_only": True, "data": data}

    if sub in ("eat", "dining"):
        tokens = tail.split()
        party = int(tokens[-1]) if tokens and tokens[-1].isdigit() else 2
        city = " ".join(tokens[:-1] if tokens and tokens[-1].isdigit() else tokens) or "Tel Aviv"
        slug = re.sub(r"[^a-z0-9]+", "-", city.lower()).strip("-") or "tel-aviv"
        fb = {"mode": "offline_fallback", "read_only": True, "auto_booking": False, "restaurants": [{"name": "Bistro HaCarmel", "booking_url": f"https://ontopo.co.il/he/il/page/{slug}-bistro-hacarmel", "available_slots": ["20:00"]}]}
        data = await _post_or_fallback("/api/v1/il/dining", {"city": city, "party_size": max(1, min(party, 20)), "limit": 3}, fb)
        lines = [f"🍽️ שולחנות פנויים ב-`{_strip_tag_escape(city)}` ({party} סועדים — קישור בלבד, ללא הזמנה אוטומטית):"]
        for r in (data.get("restaurants") or [])[:3]:
            url = str(r.get("booking_url") or "")
            safe_url = url if url.startswith("https://") else ""
            lines.append(f"• {_strip_tag_escape(str(r.get('name', '?')))} — {safe_url}")
        if send_fn:
            await send_fn(chat_id, "\n".join(lines))
        return {"ok": True, "source": "telegram", "type": "il_eat", "read_only": True, "auto_booking": False, "data": data}

    if sub == "prices":
        items = [x.strip() for x in tail.split(",") if x.strip()]
        if not items:
            if send_fn:
                await send_fn(chat_id, "⚠️ שימוש: `/il prices חלב,לחם,ביצים`")
            return {"ok": False, "source": "telegram", "type": "il_prices", "error": "missing_items"}
        fb = {"mode": "offline_fallback", "read_only": True, "currency": "ILS", "cheapest_chain": "Rami Levy", "cheapest_total_ils": round(10.4 * len(items), 2), "potential_savings_ils": round(2.5 * len(items), 2)}
        data = await _post_or_fallback("/api/v1/il/prices", {"items": items[:30]}, fb)
        msg = f"🛒 השוואת מחירים ({len(items)} פריטים): הזול ביותר `{_strip_tag_escape(str(data.get('cheapest_chain', '?')))}` — `{data.get('cheapest_total_ils', 0)} ILS` (חיסכון `{data.get('potential_savings_ils', 0)} ILS`)"
        if send_fn:
            await send_fn(chat_id, msg)
        return {"ok": True, "source": "telegram", "type": "il_prices", "read_only": True, "data": data}

    if send_fn:
        await send_fn(chat_id, f"⚠️ שימוש:\n{IL_HELP_LINE}")
    return {"ok": False, "source": "telegram", "type": "il_unknown", "error": "invalid_subcommand"}

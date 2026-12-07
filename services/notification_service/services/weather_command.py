"""Fast Telegram /weather command handler powered by Tomorrow.io MCP App."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from services.notification_service.services import telegram_client as _tg
from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.telegram_ui import format_task_result_card

logger = logging.getLogger(__name__)
DEFAULT_CITY, DEFAULT_LAT, DEFAULT_LNG = "Rishon LeZion", 31.9730, 34.7925
_ALERT_INSTR = "השב בעברית והדגש בראש ההודעה התראות פעולה (גשם >= 40%, עומס חום/קור, AQI חריג או אבקנים)."


def build_weather_prompt(raw_args: str) -> str:
    """Build a focused Tomorrow.io MCP prompt for default, single, multi-city, aqi, or fire."""
    cleaned = raw_args.strip()
    mode, _, tail = cleaned.partition(" ")
    if mode.lower() == "aqi":
        target = tail.strip() or f"{DEFAULT_CITY} (latitude={DEFAULT_LAT}, longitude={DEFAULT_LNG})"
        return f'הצג דוח איכות אוויר (AQI), מזהמים (PM2.5, PM10, O3) באמצעות tio_mcp_apps_show_aqi_pollutant ואבקנים/אלרגנים באמצעות tio_mcp_apps_show_aqi_pollen עבור {target} עם units="metric", כולל המלצה ברורה בעברית האם בטוח לצאת לריצה בחוץ. {_ALERT_INSTR}'
    if mode.lower() == "fire":
        fc = [c.strip() for c in tail.split(",") if c.strip()][:6]
        fc = fc if len(fc) >= 2 else ([DEFAULT_CITY, "Tel Aviv"] if not fc else [fc[0], "Tel Aviv" if fc[0].lower() == DEFAULT_CITY.lower() else DEFAULT_CITY])
        return f'הצג מדד סיכון שריפות (FWI) ורוחות באמצעות tio_mcp_apps_show_fire עבור הערים: {", ".join(fc)} עם units="metric" (המר כל עיר לקואורדינטות). {_ALERT_INSTR}'
    cities = [c.strip() for c in cleaned.split(",") if c.strip()][:6]
    if not cities:
        return f'הצג תחזית מזג אוויר, השוואה לאתמול (tio_mcp_apps_show_summary) ואיכות אוויר (tio_mcp_apps_show_aqi_mini) עבור {DEFAULT_CITY} (latitude={DEFAULT_LAT}, longitude={DEFAULT_LNG}, units="metric"). {_ALERT_INSTR}'
    if len(cities) == 1:
        return f'הצג תחזית מזג אוויר, השוואה לאתמול (tio_mcp_apps_show_summary) ואיכות אוויר (tio_mcp_apps_show_aqi_mini) עבור {cities[0]} עם units="metric" (המר לקואורדינטות). {_ALERT_INSTR}'
    return f'השווה במקביל מזג אוויר בין הערים: {", ".join(cities)} באמצעות tio_mcp_apps_show_current_6 עם units="metric" (המר כל עיר לקואורדינטות). {_ALERT_INSTR}'


async def handle_weather_command(chat_id: str, raw_args: str = "") -> dict[str, Any]:
    """Dispatch /weather [city | aqi | fire] to ops-agent-service (fast_mode=True) and reply in Telegram."""
    send_safe = resolve_hook("_telegram_send_safe", _tg._telegram_send_safe)
    api_post = resolve_hook("_telegram_api_post", _tg._telegram_api_post)
    await api_post("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    prompt = build_weather_prompt(raw_args)
    payload = {"prompt": prompt, "session_id": f"telegram:{chat_id}", "fast_mode": True, "auto_approve": settings.telegram_auto_execute, "source": "telegram"}
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(f"{settings.ops_agent_service_url.rstrip('/')}/api/v1/ops/run", json=payload)
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        logger.warning("Telegram /weather failed for chat '%s': %s", chat_id, exc)
        await send_safe(chat_id, f"⚠️ שגיאה בשליפת מזג האוויר: {exc}")
        return {"ok": False, "source": "telegram", "type": "weather", "chat_id": chat_id, "error": str(exc)}
    output = str(data.get("supervisor_output") or "לא התקבלה תחזית מזג אוויר.")
    await send_safe(chat_id, format_task_result_card(output))
    return {"ok": True, "source": "telegram", "type": "weather", "chat_id": chat_id, "output": output, "prompt": prompt}


_handle_weather_command = handle_weather_command

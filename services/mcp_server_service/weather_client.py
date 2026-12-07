"""Backwards-compatible re-export of shared Tomorrow.io MCP weather client."""

from __future__ import annotations

from shared.weather_client import (
    DEFAULT_WEATHER_CITY,
    DEFAULT_WEATHER_LAT,
    DEFAULT_WEATHER_LNG,
    WEATHER_CACHE_TTL_SECONDS,
    fetch_tomorrow_io_summary,
    read_weather_env,
)

__all__ = [
    "DEFAULT_WEATHER_CITY",
    "DEFAULT_WEATHER_LAT",
    "DEFAULT_WEATHER_LNG",
    "WEATHER_CACHE_TTL_SECONDS",
    "fetch_tomorrow_io_summary",
    "read_weather_env",
]

"""Configuration and untrusted-data wrapper for israel_lifeops_service (:8013)."""

from __future__ import annotations

import re
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_HTTP_TIMEOUT_SECONDS = 15.0


class IsraelLifeOpsSettings(BaseSettings):
    """Read-Only Israel Life-Ops settings with strict HTTP timeout and offline fallback."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "israel-lifeops-service"
    israel_lifeops_port: int = 8013
    il_default_city: str = "rishon_lezion"
    il_http_timeout_seconds: float = Field(default=5.0, gt=0.0, le=MAX_HTTP_TIMEOUT_SECONDS)
    il_lifeops_offline_fallback: bool = True

    il_gtfs_api_url: str = ""
    il_gtfs_api_key: str = ""
    il_packages_api_url: str = ""
    il_packages_api_key: str = ""
    il_ontopo_api_url: str = ""
    il_ontopo_api_key: str = ""
    il_prices_api_url: str = ""
    il_prices_api_key: str = ""
    il_deals_api_url: str = ""
    il_deals_api_key: str = ""
    il_deals_live_scrape_enabled: bool = False
    il_deals_db_path: str = "data/israel_deals_watchlist.db"
    il_shelters_live_enabled: bool = False
    il_shelters_api_url: str = "https://data.gov.il/api/3/action/datastore_search"
    il_shelters_allowed_hosts: str = "data.gov.il"
    il_shelters_resource_id: str = ""
    il_fx_usd_to_ils: float = Field(default=3.70, gt=0.0)
    il_fx_eur_to_ils: float = Field(default=4.00, gt=0.0)

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    auth_required: bool = True
    il_bills_auth_required: bool = True
    jwt_secret_key: str = "dev-insecure-change-in-production"
    jwt_algorithm: str = "HS256"


def wrap_untrusted_data(content: str, source: str) -> str:
    """Wrap external Read-Only connector content in escaped <untrusted_data> delimiters."""
    safe_source = re.sub(r"[^a-zA-Z0-9_.:-]", "_", (source or "il_lifeops").strip()) or "il_lifeops"
    escaped = re.sub(r"</\s*untrusted_data\s*>", "&lt;/untrusted_data&gt;", content or "", flags=re.I)
    return f'<untrusted_data source="{safe_source}">\n{escaped}\n</untrusted_data>'


@lru_cache
def get_israel_lifeops_settings() -> IsraelLifeOpsSettings:
    """Return cached IsraelLifeOpsSettings instance."""
    return IsraelLifeOpsSettings()

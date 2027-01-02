"""Configuration for oref-alerts-service (:8017, Phase 44 + Phase 45)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from shared.schemas_phase44_oref import OREF_ALERTS_URL, OREF_HISTORY_URL


class OrefAlertsSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "oref-alerts-service"
    oref_service_port: int = 8017
    oref_live_enabled: bool = False
    oref_offline_fallback: bool = True
    oref_auto_poll: bool = True
    oref_poll_interval_seconds: float = 1.0
    oref_http_timeout_seconds: float = 5.0
    oref_alerts_url: str = OREF_ALERTS_URL
    oref_history_url: str = OREF_HISTORY_URL
    oref_target_cities: str = "*"
    oref_notify_enabled: bool = False
    oref_voice_alerts_enabled: bool = True
    notification_service_url: str = "http://notification-service:8007"
    oref_state_db_path: str = "/app/data/oref_alerts.db"
    oref_database_url: str = ""
    oref_history_limit: int = 100
    oref_db_query_timeout_seconds: float = 5.0

    # Phase 45: Kafka event bus, debounce & proactive degraded monitoring
    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    oref_direct_notify_fallback: bool = False
    oref_debounce_seconds: float = 7.0
    oref_degraded_alert_seconds: float = 60.0
    oref_degraded_cooldown_seconds: float = 900.0


@lru_cache
def get_oref_settings() -> OrefAlertsSettings:
    return OrefAlertsSettings()

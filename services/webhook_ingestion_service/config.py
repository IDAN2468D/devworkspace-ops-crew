"""Configuration for webhook_ingestion_service (Phase 19, :8010)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class WebhookIngestionSettings(BaseSettings):
    """Environment-backed settings with strict anti-replay cap and offline fallbacks."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "webhook-ingestion-service"
    webhook_ingestion_port: int = 8010
    webhook_replay_window_seconds: int = Field(default=300, ge=1, le=300)
    webhook_dedup_ttl_seconds: int = Field(default=86400, ge=60)
    webhook_require_signature: bool = True
    webhook_require_timestamp: bool = True

    github_webhook_secret: str = ""
    gmail_webhook_secret: str = ""
    gmail_webhook_token: str = ""
    alertmanager_webhook_secret: str = ""
    whatsapp_webhook_secret: str = ""

    redis_enabled: bool = False
    redis_url: str = "redis://redis:6379/0"
    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    webhook_dlq_consumer_group: str = "webhook-ingestion-dlq-group"

    audit_service_url: str = "http://audit-service:8009"
    ops_agent_service_url: str = "http://ops-agent-service:8004"
    webhook_auto_triage: bool = False

    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"

    def secret_for_provider(self, provider: str) -> str:
        """Return the configured HMAC signing secret for the given webhook provider."""
        key = (provider or "").strip().lower()
        mapping = {
            "github": self.github_webhook_secret,
            "gmail": self.gmail_webhook_secret or self.gmail_webhook_token,
            "alertmanager": self.alertmanager_webhook_secret,
            "whatsapp": self.whatsapp_webhook_secret,
        }
        return mapping.get(key, "")


@lru_cache
def get_webhook_settings() -> WebhookIngestionSettings:
    """Return cached WebhookIngestionSettings instance."""
    return WebhookIngestionSettings()

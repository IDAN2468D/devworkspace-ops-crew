"""Configuration for billing_service (Phase 35C, :8014)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class BillingSettings(BaseSettings):
    """Environment-backed settings for tenant plans, quotas, and signed webhooks."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "billing-service"
    billing_service_port: int = 8014
    billing_db_path: str = "data/billing_entitlements.db"
    billing_webhook_secret: str = ""
    billing_require_signature: bool = True

    billing_free_mcp_limit: int = Field(default=100, ge=1)
    billing_free_token_limit: int = Field(default=100_000, ge=1)
    billing_pro_mcp_limit: int = Field(default=5_000, ge=1)
    billing_pro_token_limit: int = Field(default=2_000_000, ge=1)
    billing_enterprise_mcp_limit: int = Field(default=100_000, ge=1)
    billing_enterprise_token_limit: int = Field(default=50_000_000, ge=1)

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    auth_required: bool = False
    jwt_secret_key: str = "dev-insecure-change-in-production"
    jwt_algorithm: str = "HS256"

    @field_validator("billing_service_port", mode="before")
    @classmethod
    def _parse_k8s_service_port(cls, value: Any) -> int:
        if isinstance(value, str) and value.strip().startswith("tcp://"):
            return int(value.strip().rsplit(":", 1)[-1])
        return int(value)

    def tier_limits(self, tier: str) -> tuple[int, int]:
        """Return (monthly_mcp_limit, monthly_token_limit) for a plan tier."""
        key = (tier or "free").strip().lower()
        if key == "enterprise":
            return (self.billing_enterprise_mcp_limit, self.billing_enterprise_token_limit)
        if key == "pro":
            return (self.billing_pro_mcp_limit, self.billing_pro_token_limit)
        return (self.billing_free_mcp_limit, self.billing_free_token_limit)


@lru_cache
def get_billing_settings() -> BillingSettings:
    """Return cached BillingSettings instance."""
    return BillingSettings()

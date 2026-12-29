"""Configuration for crm_service (Phase 40, :8015)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from shared.schemas_phase40_crm import CRM_CRITICAL_DEAL_THRESHOLD, CRM_SERVICE_PORT


class CRMSettings(BaseSettings):
    """Environment-backed settings for the multi-tenant AI-Native CRM Core service."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "crm-service"
    crm_service_port: int = CRM_SERVICE_PORT
    crm_database_url: str = ""
    crm_critical_deal_threshold: float = Field(default=float(CRM_CRITICAL_DEAL_THRESHOLD), gt=0)
    crm_seed_demo: bool = True

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    auth_required: bool = False
    jwt_secret_key: str = "dev-insecure-change-in-production"
    jwt_algorithm: str = "HS256"

    @field_validator("crm_service_port", mode="before")
    @classmethod
    def _parse_k8s_service_port(cls, value: Any) -> int:
        if isinstance(value, str) and value.strip().startswith("tcp://"):
            return int(value.strip().rsplit(":", 1)[-1])
        return int(value)


@lru_cache
def get_crm_settings() -> CRMSettings:
    """Return cached CRMSettings instance."""
    return CRMSettings()


__all__ = ["CRMSettings", "get_crm_settings"]

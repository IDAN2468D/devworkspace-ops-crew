"""Configuration for memory_consolidation_service (Phase 21, :8012)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MemoryConsolidationSettings(BaseSettings):
    """Environment-backed settings for decay, confidence threshold, DB, Chroma, and Kafka."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "memory-consolidation-service"
    memory_consolidation_port: int = 8012
    memory_decay_half_life_days: float = Field(default=30.0, gt=0.0)
    memory_min_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    memory_offline_fallback: bool = True

    db_enabled: bool = False
    database_url: str = ""
    chroma_enabled: bool = False
    chroma_persist_dir: str = "./data/chroma_memory"
    chroma_collection_name: str = "consolidated_memories"

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    memory_consumer_group: str = "memory-consolidation-group"

    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"


@lru_cache
def get_memory_settings() -> MemoryConsolidationSettings:
    """Return cached MemoryConsolidationSettings instance."""
    return MemoryConsolidationSettings()

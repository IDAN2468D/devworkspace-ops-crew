from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class AuditServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "audit-service"
    mongo_uri: str = "mongodb://mongodb:27017"
    mongo_db_name: str = "devworkspace_audit"
    mongo_enabled: bool = False

    ops_agent_service_url: str = "http://ops-agent-service:8004"
    replay_timeout_seconds: float = 60.0

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    audit_consumer_group: str = "audit-service-group"


@lru_cache
def get_audit_settings() -> AuditServiceSettings:
    return AuditServiceSettings()

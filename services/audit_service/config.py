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

    audit_ledger_signing_key: str = ""
    jwt_secret_key: str = ""

    def resolved_ledger_signing_key(self) -> str | None:
        return self.audit_ledger_signing_key.strip() or self.jwt_secret_key.strip() or None


@lru_cache
def get_audit_settings() -> AuditServiceSettings:
    return AuditServiceSettings()

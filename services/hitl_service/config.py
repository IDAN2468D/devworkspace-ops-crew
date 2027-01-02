from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class HITLServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "hitl-service"
    database_url: str = "sqlite:///./data/hitl_service.db"

    use_real_mcp: bool = False
    github_personal_access_token: str = ""
    google_user_token_path: str = "./secrets/google_user_token.json"

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"

    # Phase 18: Local PC Ops Bridge (live execution when approved via HITL)
    pc_bridge_enabled: bool = False
    pc_bridge_url: str = "http://host.docker.internal:8787"
    pc_bridge_secret: str = ""
    pc_bridge_timeout_seconds: float = 15.0

    # Phase 45: Pikud HaOref Alerts v2 (HITL execution target)
    oref_alerts_service_url: str = "http://oref-alerts-service:8017"
    oref_alerts_timeout_seconds: float = 5.0


@lru_cache
def get_hitl_settings() -> HITLServiceSettings:
    return HITLServiceSettings()

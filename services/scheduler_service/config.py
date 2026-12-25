from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class SchedulerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "scheduler-service"
    database_url: str = "sqlite:///./data/scheduler.db"
    ops_agent_service_url: str = "http://ops-agent-service:8004"
    rag_service_url: str = "http://rag-service:8003"
    hitl_service_url: str = "http://hitl-service:8002"
    notification_service_url: str = "http://notification-service:8007"
    il_lifeops_service_url: str = "http://israel-lifeops-service:8013"

    github_personal_access_token: str = ""
    google_user_token_path: str = "/app/secrets/google_user_token.json"

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"

    scheduler_auto_start: bool = False
    morning_brief_interval_minutes: int = 1440
    drive_sync_interval_minutes: int = 60


@lru_cache
def get_scheduler_settings() -> SchedulerSettings:
    return SchedulerSettings()

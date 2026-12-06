from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class NotificationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "notification-service"
    hitl_service_url: str = "http://hitl-service:8002"
    ops_agent_service_url: str = "http://ops-agent-service:8004"
    scheduler_service_url: str = "http://scheduler-service:8006"

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    kafka_group_id: str = "notification-service-group"

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_webhook_secret: str = ""
    telegram_polling_enabled: bool = True
    telegram_auto_execute: bool = False
    telegram_voice_reply_enabled: bool = True
    telegram_voice_name: str = "he-IL-HilaNeural"
    simli_mini_app_url: str = ""

    use_real_mcp: bool = False
    google_user_token_path: str = "./secrets/google_user_token.json"
    telegram_email_notifications_enabled: bool = True
    telegram_pdf_on_approve_enabled: bool = True
    telegram_notification_email: str = ""

    slack_webhook_url: str = ""
    slack_signing_secret: str = ""

    whatsapp_cloud_enabled: bool = False
    whatsapp_cloud_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_allowed_numbers: str = ""
    whatsapp_default_template_name: str = "ops_morning_brief"

    redis_enabled: bool = False
    redis_url: str = "redis://redis:6379/0"
    notification_debounce_window_seconds: int = 60


@lru_cache
def get_notification_settings() -> NotificationSettings:
    return NotificationSettings()

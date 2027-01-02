from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class NotificationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "notification-service"
    hitl_service_url: str = "http://hitl-service:8002"
    ops_agent_service_url: str = "http://ops-agent-service:8004"
    scheduler_service_url: str = "http://scheduler-service:8006"
    il_lifeops_service_url: str = "http://israel-lifeops-service:8013"

    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    kafka_group_id: str = "notification-service-group"

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_allowed_user_ids: str = ""
    telegram_webhook_secret: str = ""
    telegram_polling_enabled: bool = True
    telegram_auto_execute: bool = False
    telegram_voice_reply_enabled: bool = True
    telegram_voice_name: str = "he-IL-HilaNeural"
    simli_mini_app_url: str = ""
    voice_access_secret: str = ""
    voice_pwa_public_url: str = "http://localhost:8090"
    voice_launch_token_ttl_seconds: int = 120
    control_plane_url: str = Field(default="http://localhost:8091/control-plane/")

    use_real_mcp: bool = False
    google_user_token_path: str = "./secrets/google_user_token.json"
    telegram_email_notifications_enabled: bool = True
    telegram_pdf_on_approve_enabled: bool = True
    telegram_notification_email: str = ""

    slack_webhook_url: str = ""
    slack_signing_secret: str = ""

    redis_enabled: bool = False
    redis_url: str = "redis://redis:6379/0"
    notification_debounce_window_seconds: int = 60

    # Phase 18: Local PC Ops Bridge control & Kill Switch
    pc_bridge_enabled: bool = False
    pc_bridge_url: str = "http://host.docker.internal:8787"
    pc_bridge_secret: str = ""

    # Android Auto-Launcher (MacroDroid HTTPS Webhook + Deep-Link fallback)
    phone_bridge_webhook_url: str = ""
    phone_bridge_token: str = ""
    phone_allowed_apps: str = "waze,whatsapp,spotify,youtube,maps,gmail,calendar,camera,clock"

    # Smart Routines & Context Macros (/macro)
    macro_enabled: bool = True
    macro_catalog_json: str = ""

    # Phase 45: Pikud HaOref Alerts v2 (Kafka consumer, opt-in HA webhook & shelter macro)
    oref_alerts_service_url: str = "http://oref-alerts-service:8017"
    oref_webhook_enabled: bool = False
    oref_webhook_url: str = ""
    oref_webhook_token: str = ""
    oref_webhook_allowlist: str = ""
    oref_shelter_macro_enabled: bool = False
    oref_map_font_path: str = ""
    oref_countdown_edit_interval_seconds: int = 15
    oref_video_alerts_enabled: bool = False
    oref_sim_video_path: str = "/app/assets/oref_interception_sim.mp4"
    oref_video_cooldown_seconds: int = 120
    oref_news_auto_enabled: bool = False
    oref_news_poll_interval_seconds: int = 900
    oref_news_max_items: int = 6
    oref_news_feeds_json: str = ""
    oref_news_keywords: str = ""


@lru_cache
def get_notification_settings() -> NotificationSettings:
    return NotificationSettings()

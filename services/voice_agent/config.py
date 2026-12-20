"""Configuration for the Voice Agent microservice.

Switching between local self-hosted LiveKit and LiveKit Cloud Free Tier
requires ONLY changing the LIVEKIT_* environment variables — zero code changes.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class VoiceAgentSettings(BaseSettings):
    """Environment-driven settings for the LiveKit + Gemini Live Voice Agent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    service_name: str = Field(default="voice-agent")
    gemini_api_key: str = Field(default="")

    # LiveKit connection (swap ONLY these env vars for LiveKit Cloud Free Tier)
    livekit_url: str = Field(default="ws://livekit-server:7880")
    livekit_public_url: str = Field(default="ws://localhost:7880")
    livekit_api_key: str = Field(default="devkey")
    livekit_api_secret: str = Field(default="secret")

    # Downstream MCP Gateway
    mcp_gateway_url: str = Field(default="http://mcp-server-service:8008")
    mcp_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)

    # Voice access & Telegram allowlist
    voice_access_secret: str = Field(default="")
    voice_pwa_public_url: str = Field(default="http://localhost:8090")
    telegram_allowed_user_ids: str = Field(default="")

    # Runtime & Gemini Live model settings
    voice_health_port: int = Field(default=8081, ge=1, le=65535)
    voice_gemini_model: str = Field(default="gemini-2.5-flash-native-audio-latest")
    voice_gemini_voice: str = Field(default="Aoede")
    voice_vision_max_fps: float = Field(default=10.0, gt=0.0, le=10.0)
    voice_vision_max_bytes: int = Field(default=524_288, ge=1024, le=524_288)

    @property
    def allowed_telegram_ids(self) -> set[str]:
        """Parse comma-separated Telegram user IDs into a normalized string set."""
        return {
            item.strip()
            for item in self.telegram_allowed_user_ids.split(",")
            if item.strip()
        }


@lru_cache(maxsize=1)
def get_voice_agent_settings() -> VoiceAgentSettings:
    """Return a cached VoiceAgentSettings instance."""
    return VoiceAgentSettings()

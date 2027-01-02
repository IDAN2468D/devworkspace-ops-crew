"""API Gateway settings, path-normalization middleware, and lifespan factory."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

import httpx
from fastapi import FastAPI
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.types import ASGIApp, Receive, Scope, Send

from shared.events import KafkaEventBus


class GatewaySettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "api-gateway"
    auth_service_url: str = "http://auth-service:8001"
    hitl_service_url: str = "http://hitl-service:8002"
    rag_service_url: str = "http://rag-service:8003"
    ops_agent_service_url: str = "http://ops-agent-service:8004"
    search_service_url: str = "http://search-service:8005"
    scheduler_service_url: str = "http://scheduler-service:8006"
    notification_service_url: str = "http://notification-service:8007"
    mcp_server_service_url: str = "http://mcp-server-service:8008"
    audit_service_url: str = "http://audit-service:8009"
    webhook_ingestion_service_url: str = "http://webhook-ingestion-service:8010"
    memory_consolidation_service_url: str = "http://memory-consolidation-service:8012"
    crm_service_url: str = "http://crm-service:8015"
    oref_alerts_service_url: str = "http://oref-alerts-service:8017"
    oref_alerts_enabled: bool = True
    webhook_proxy_enabled: bool = False

    github_webhook_secret: str = ""
    gmail_webhook_token: str = ""
    alertmanager_webhook_secret: str = ""
    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"
    webhook_auto_triage: bool = False

    jwt_secret_key: str = "dev-insecure-change-in-production"
    jwt_algorithm: str = "HS256"
    auth_required: bool = False

    rate_limit_enabled: bool = True
    rate_limit_requests: int = 120
    rate_limit_window_seconds: int = 60
    redis_enabled: bool = False
    redis_url: str = "redis://redis:6379/0"

    simli_api_key: str = ""
    simli_face_id: str = "14c60d62-6ebf-424d-b626-1f4f91c33b04"
    a2a_enabled: bool = True

    livekit_url: str = "ws://livekit:7880"
    livekit_public_url: str = "ws://localhost:7880"
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    voice_access_secret: str = ""
    telegram_allowed_user_ids: str = ""
    voice_launch_token_single_use: bool = True
    # Phase 17 Track 1: header-driven MCP rate limit & cache
    mcp_rate_limit_enabled: bool = True
    mcp_rate_limit_requests: int = 60
    mcp_rate_limit_window_seconds: int = 60
    mcp_cache_enabled: bool = True


@lru_cache
def get_gateway_settings() -> GatewaySettings:
    return GatewaySettings()


class NormalizePathMiddleware:
    """Collapse accidental double slashes (e.g. //health when gateway_url has a trailing /)."""

    def __init__(self, asgi_app: ASGIApp) -> None:
        self.asgi_app = asgi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and "//" in scope.get("path", ""):
            scope = dict(scope)
            scope["path"] = re.sub(r"/{2,}", "/", scope["path"])
        await self.asgi_app(scope, receive, send)


def create_lifespan(event_bus: KafkaEventBus):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.http_client = httpx.AsyncClient(timeout=60.0)
        await event_bus.start_producer()
        try:
            yield
        finally:
            await event_bus.stop()
            await app.state.http_client.aclose()

    return lifespan

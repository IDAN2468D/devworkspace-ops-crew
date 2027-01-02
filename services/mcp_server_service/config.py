from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class MCPServerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "mcp-server-service"
    transport: str = "streamable-http"

    search_service_url: str = "http://search-service:8005"
    rag_service_url: str = "http://rag-service:8003"
    hitl_service_url: str = "http://hitl-service:8002"
    scheduler_service_url: str = "http://scheduler-service:8006"
    ops_agent_service_url: str = "http://ops-agent-service:8004"
    prometheus_url: str = "http://prometheus:9090"
    tempo_url: str = "http://tempo:3200"
    sre_live_enabled: bool = False

    database_url: str = "sqlite:///./data/hitl.db"
    jira_base_url: str = ""
    jira_email: str = ""
    jira_api_token: str = ""
    github_personal_access_token: str = ""
    github_default_repo: str = "IDAN2468D/mcp-ai-ide-core"

    jwt_secret_key: str = "dev-insecure-change-in-production"
    jwt_algorithm: str = "HS256"
    auth_required: bool = False

    voice_tasks_db_path: str = "data/voice_tasks.db"
    voice_route_to_apev: bool = False
    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"

    # Phase 17 Track 1: distributed URL-mode elicitation state
    elicitation_ttl_seconds: int = 300
    elicitation_hmac_secret: str = ""
    elicitation_base_url: str = "https://auth.devworkspace.local/elicit"
    redis_enabled: bool = False
    redis_url: str = "redis://redis:6379/0"

    # Phase 18: Local PC Ops Bridge (Zero-Trust loopback daemon)
    pc_bridge_enabled: bool = False
    pc_bridge_url: str = "http://host.docker.internal:8787"
    pc_bridge_secret: str = ""
    pc_bridge_timeout_seconds: float = 10.0

    # Phase 44: Pikud HaOref Alerts MCP & Poller service
    oref_alerts_enabled: bool = True
    oref_alerts_service_url: str = "http://oref-alerts-service:8017"
    oref_alerts_timeout_seconds: float = 5.0


@lru_cache
def get_mcp_server_settings() -> MCPServerSettings:
    return MCPServerSettings()

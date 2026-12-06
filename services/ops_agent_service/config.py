from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class OpsAgentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "ops-agent-service"
    google_api_key: str = ""
    gemini_model_id: str = "gemini-3.5-flash-lite"
    ops_fast_single_agent_for_telegram: bool = True

    # Inter-service REST URLs
    hitl_service_url: str = "http://hitl-service:8002"
    rag_service_url: str = "http://rag-service:8003"
    search_service_url: str = "http://search-service:8005"
    mcp_server_service_url: str = "http://mcp-server-service:8008"
    custom_mcp_url: str = "http://mcp-server-service:8008"
    use_unified_mcp_gateway: bool = True

    # MCP Configuration
    use_real_mcp: bool = False
    google_oauth_credentials_path: str = "./secrets/gdrive-oauth.json"
    google_user_token_path: str = "./secrets/google_user_token.json"
    mcp_gmail_cmd: str = "npx -y @gongrzhe/server-gmail-autoauth-mcp"
    mcp_drive_cmd: str = "npx -y @modelcontextprotocol/server-gdrive"
    mcp_calendar_cmd: str = "npx -y @cocal/google-calendar-mcp"
    mcp_github_cmd: str = "npx -y @modelcontextprotocol/server-github"
    mcp_jira_cmd: str = ""
    mcp_postgres_cmd: str = ""
    github_personal_access_token: str = ""
    github_default_repo: str = "IDAN2468D/mcp-ai-ide-core"

    # Kafka
    kafka_enabled: bool = False
    kafka_bootstrap_servers: str = "kafka:9092"

    # Redis / Conversation Memory
    redis_enabled: bool = False
    redis_url: str = "redis://redis:6379/0"

    # Phase 7: Autonomous Ops, Output Budgeting & Learned Memory
    output_budget_chars: int = 4000
    learned_memory_enabled: bool = True
    learned_memory_use_chroma: bool = False
    chroma_host: str = "chromadb"
    chroma_port: int = 8000
    dbos_enabled: bool = False

    # Phase 8: 9 Core Life-Ops Read-Only MCP Servers (empty/disabled by default)
    mcp_notion_url: str = ""
    mcp_monday_url: str = ""
    mcp_todoist_url: str = ""
    mcp_todoist_cmd: str = ""
    todoist_api_token: str = ""
    mcp_slack_url: str = ""
    mcp_whatsapp_cmd: str = ""
    mcp_stripe_url: str = ""
    mcp_firecrawl_cmd: str = ""
    mcp_youtube_cmd: str = ""
    mcp_homeassistant_url: str = ""
    mcp_google_home_url: str = ""
    google_home_token: str = ""
    google_home_token_path: str = "./secrets/google_home_token.json"

    # Phase 8: 9 Extended Creative, Sales & Lifestyle Read-Only MCP Servers (empty/disabled by default)
    mcp_canva_url: str = ""
    mcp_hubspot_url: str = ""
    mcp_zapier_url: str = ""
    mcp_airtable_cmd: str = ""
    mcp_gmaps_cmd: str = ""
    google_maps_api_key: str = ""
    mcp_airbnb_cmd: str = ""
    mcp_weather_cmd: str = ""
    mcp_spotify_cmd: str = ""
    mcp_obsidian_cmd: str = ""
    mcp_notion_cmd: str = ""
    notion_token: str = ""
    mcp_slack_cmd: str = ""
    slack_bot_token: str = ""
    slack_team_id: str = ""


@lru_cache
def get_ops_settings() -> OpsAgentSettings:
    return OpsAgentSettings()

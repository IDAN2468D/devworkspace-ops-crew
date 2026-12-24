from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class OpsAgentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    service_name: str = "ops-agent-service"
    google_api_key: str = ""
    gemini_model_id: str = "gemini-3.5-flash-lite"
    ops_fast_single_agent_for_telegram: bool = True
    fast_ops_dynamic_tool_filter: bool = True
    fast_ops_max_tools: int = 8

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

    # Phase 12: APEV Orchestrator (Analyze -> Plan -> Execute -> Verify)
    apev_enabled: bool = True
    apev_max_replans: int = 2
    apev_verify_min_confidence: float = 0.65

    # Phase 14: Specialist Agents (QA, DBA, Fitness, EvalQuality)
    phase14_agents_enabled: bool = True
    qa_e2e_timeout_seconds: int = 15
    dba_explain_limit: int = 50
    eval_quality_lookback_hours: int = 24

    # Phase 8: 8 Active Life-Ops & Lifestyle MCP Servers (empty/disabled by default)
    mcp_notion_url: str = ""
    mcp_notion_cmd: str = ""
    notion_token: str = ""
    mcp_todoist_url: str = ""
    mcp_todoist_cmd: str = ""
    todoist_api_token: str = ""
    mcp_slack_url: str = ""
    mcp_slack_cmd: str = ""
    slack_bot_token: str = ""
    slack_team_id: str = ""
    mcp_youtube_cmd: str = ""
    mcp_canva_url: str = ""
    mcp_canva_cmd: str = ""
    mcp_airbnb_cmd: str = ""
    mcp_weather_url: str = ""
    mcp_weather_cmd: str = ""
    default_weather_city: str = "Rishon LeZion"
    default_weather_lat: float = 31.9730
    default_weather_lng: float = 34.7925
    mcp_spotify_cmd: str = ""

    # Phase 11A: DevOps & Engineering MCP Servers (empty/disabled by default)
    mcp_context7_url: str = ""
    mcp_context7_cmd: str = ""
    mcp_playwright_cmd: str = ""
    mcp_sentry_url: str = ""
    sentry_auth_token: str = ""
    mcp_docker_cmd: str = ""

    # Phase 11B: Social, Design & Product MCP Servers (empty/disabled by default)
    mcp_figma_url: str = ""
    mcp_figma_cmd: str = ""
    figma_api_key: str = ""
    mcp_linear_url: str = ""
    mcp_telegram_cmd: str = ""
    telegram_api_id: str = ""
    telegram_api_hash: str = ""
    mcp_meta_cmd: str = ""
    mcp_discord_cmd: str = ""
    mcp_reddit_cmd: str = ""

    # Phase 11C: Travel, Health & Content MCP Servers (empty/disabled by default)
    mcp_flights_cmd: str = ""
    amadeus_api_key: str = ""
    amadeus_api_secret: str = ""
    mcp_strava_cmd: str = ""
    strava_client_id: str = ""
    strava_client_secret: str = ""
    mcp_garmin_cmd: str = ""
    mcp_rss_cmd: str = ""

    # Android Phone Bridge (MacroDroid HTTPS webhook + allowlist)
    phone_bridge_webhook_url: str = ""
    phone_bridge_token: str = ""
    phone_allowed_apps: str = ""

    # Phase 30B: Agent Loop & Denial-of-Wallet (DoW) Circuit Breaker
    loop_guard_max_turns: int = 12
    loop_guard_max_identical_calls: int = 3
    loop_guard_max_run_usd: float = 0.50
    loop_guard_cron_max_usd: float = 0.25
    loop_guard_cache_miss_streak: int = 4


@lru_cache
def get_ops_settings() -> OpsAgentSettings:
    return OpsAgentSettings()

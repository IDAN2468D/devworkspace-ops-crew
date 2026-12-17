"""Dynamic bilingual tool router for FastOpsAgent (Phase 13 Upgrade 1)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from services.ops_agent_service.agents_core import (
    _sanitize_gemini_schema,
    search_hybrid_specs,
)
from services.ops_agent_service.mcp_connectors import MCPToolBundle

ToolCategory = Literal[
    "workspace",
    "github_devops",
    "sre_observability",
    "finance_markets",
    "personal_lifeops",
    "creative_social",
    "travel_health",
]

CATEGORY_ORDER: tuple[ToolCategory, ...] = (
    "workspace",
    "github_devops",
    "sre_observability",
    "finance_markets",
    "personal_lifeops",
    "creative_social",
    "travel_health",
)

FALLBACK_CATEGORIES: tuple[ToolCategory, ...] = ("workspace", "github_devops")
EmbeddingScorerFn = Callable[[str, ToolCategory], float]

CATEGORY_KEYWORDS: dict[ToolCategory, tuple[str, ...]] = {
    "workspace": (
        "gmail", "email", "mail", "draft", "inbox", "drive", "pdf", "spec", "docs",
        "calendar", "meeting", "event", "schedule", "invite",
        "מייל", "דוא\"ל", "טיוטה", "יומן", "פגישה", "דרייב", "מסמך", "קובץ",
    ),
    "github_devops": (
        "github", " pr ", "pr#", "pull request", "issue", "repo", "commit", "diff", "jira",
        " ci ", "ci/cd", "pipeline", "playwright", "context7", "linear", "review",
        "גיטהאב", "קוד", "ביקורת קוד", "באג", "ג'ירה",
    ),
    "sre_observability": (
        "sre", "incident", "outage", "alert", "dlq", "sentry", "docker", "postgres",
        "sql", "database", "query", "latency", "crash", "error", "500", "503", "logs",
        "תקלה", "אירוע", "התראה", "שגיאה", "נפילה", "מסד נתונים", "לוגים",
    ),
    "finance_markets": (
        "stock", "stocks", "portfolio", "market", "ticker", "tiingo", "coupler",
        "usd", "ils", "btc", "crypto", "nvda", "msft", "nasdaq", "cashflow", "budget",
        "expense", "invoice", "stripe",
        "מניה", "מניות", "תיק", "שוק ההון", "דולר", "שקל", "תקציב", "הוצאות",
        "תזרים", "פיננסים", "חשבונית",
    ),
    "personal_lifeops": (
        "notion", "slack", "todoist", "task", "tasks", "reminder", "weather", "rain",
        "temperature", "spotify", "music", "playlist", "youtube", "transcript",
        "brief", "morning",
        "משימה", "משימות", "תזכורת", "מזג אוויר", "גשם", "מוזיקה", "פלייליסט",
        "יוטיוב", "תמלול", "בריף", "בוקר", "סלאק", "נושן",
    ),
    "creative_social": (
        "canva", "figma", "design", "logo", "banner", "export", "social", "discord",
        "reddit", "telegram", "meta", "threads", "brand", "post",
        "קנבה", "פיגמה", "עיצוב", "לוגו", "באנר", "מותג", "רשתות", "פוסט",
    ),
    "travel_health": (
        "flight", "flights", "airbnb", "hotel", "vacation", "travel", "trip",
        "strava", "garmin", "workout", "running", "jogging", "health", "sleep", "rss",
        "טיסה", "טיסות", "מלון", "חופשה", "נסיעה", "אימון", "ריצה", "ספורט",
        "בריאות", "שינה",
    ),
}


def _sanitize_mcp_tool(tool: Any) -> Any:
    functions = getattr(tool, "functions", None)
    if isinstance(functions, dict):
        for fn in functions.values():
            _sanitize_gemini_schema(getattr(fn, "parameters", None))
    return tool


def _bundle_tools_for_category(category: ToolCategory, mcp_bundle: MCPToolBundle) -> list[Any]:
    if category == "workspace":
        raw = [mcp_bundle.gmail, mcp_bundle.drive, mcp_bundle.calendar]
    elif category == "github_devops":
        raw = [mcp_bundle.github, mcp_bundle.jira, *mcp_bundle.devops.active_tools()]
    elif category == "sre_observability":
        raw = [mcp_bundle.postgres, mcp_bundle.devops.sentry, mcp_bundle.devops.docker]
    elif category == "finance_markets":
        raw = [mcp_bundle.finance.tiingo, mcp_bundle.finance.coupler]
    elif category == "personal_lifeops":
        raw = [
            mcp_bundle.lifeops.notion, mcp_bundle.lifeops.slack, mcp_bundle.lifeops.todoist,
            mcp_bundle.lifestyle.weather, mcp_bundle.lifestyle.spotify,
        ]
    elif category == "creative_social":
        raw = [mcp_bundle.lifestyle.canva, *mcp_bundle.social_product.active_tools()]
    else:
        raw = [
            mcp_bundle.lifestyle.airbnb, mcp_bundle.travel_health.flights,
            mcp_bundle.travel_health.strava, mcp_bundle.travel_health.garmin,
            mcp_bundle.travel_health.rss,
        ]
    return [tool for tool in raw if tool is not None]


def score_tool_categories(
    prompt: str,
    *,
    embedding_scorer: EmbeddingScorerFn | None = None,
) -> dict[ToolCategory, float]:
    """Score each tool category against a bilingual HE/EN prompt."""
    lowered = f" {(prompt or '').strip().lower()} "
    scores: dict[ToolCategory, float] = {}
    for category in CATEGORY_ORDER:
        overlap = 0.0
        if lowered.strip():
            for kw in CATEGORY_KEYWORDS[category]:
                if kw in lowered:
                    overlap += 2.0 if " " in kw else 1.0
        if embedding_scorer is not None and lowered.strip():
            try:
                overlap += max(0.0, float(embedding_scorer(prompt, category)))
            except Exception:
                pass
        scores[category] = overlap
    return scores


def select_relevant_tools(
    prompt: str,
    mcp_bundle: MCPToolBundle,
    base_tools: dict[str, list[Any]],
    *,
    max_tools: int = 8,
    embedding_scorer: EmbeddingScorerFn | None = None,
) -> list[Any]:
    """Select minimal core tools + top 1-2 scored categories up to max_tools."""
    limit = max(1, max_tools)
    scores = score_tool_categories(prompt, embedding_scorer=embedding_scorer)
    ranked = [
        cat for cat in sorted(CATEGORY_ORDER, key=lambda c: (-scores[c], CATEGORY_ORDER.index(c)))
        if scores[cat] > 0.0
    ]
    selected_categories: list[ToolCategory] = ranked[:2] if ranked else list(FALLBACK_CATEGORIES)

    selected: list[Any] = []
    seen_ids: set[int] = set()

    def _add(tool: Any) -> bool:
        if tool is None or len(selected) >= limit:
            return False
        tid = id(tool)
        if tid in seen_ids:
            return False
        seen_ids.add(tid)
        selected.append(_sanitize_mcp_tool(tool))
        return True

    for core_tool in base_tools.get("core", [search_hybrid_specs]):
        _add(core_tool)
    if id(search_hybrid_specs) not in seen_ids:
        _add(search_hybrid_specs)

    pools: list[list[Any]] = [
        [*base_tools.get(cat, []), *_bundle_tools_for_category(cat, mcp_bundle)]
        for cat in selected_categories
    ]
    if len(pools) == 2 and len(selected) < limit:
        remaining = limit - len(selected)
        primary_quota = max(1, (remaining * 2) // 3)
        added_primary = 0
        for tool in pools[0]:
            if added_primary >= primary_quota:
                break
            if _add(tool):
                added_primary += 1
        for tool in pools[1]:
            if len(selected) >= limit:
                break
            _add(tool)
    for pool in pools:
        for tool in pool:
            if len(selected) >= limit:
                break
            _add(tool)

    return selected[:limit]

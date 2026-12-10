import re

from pydantic import BaseModel, Field

from services.search_service.bilingual_terms import expand_bilingual_query

_CONVERSATIONAL_FILLERS: tuple[str, ...] = (
    r"\bhey\b",
    r"\bhi\b",
    r"\bhello\b",
    r"\bplease\b",
    r"\bcan you\b",
    r"\bcould you\b",
    r"\bwould you\b",
    r"\btell me about\b",
    r"\btell me\b",
    r"\bshow me\b",
    r"\bfind me\b",
    r"\bwhat is\b",
    r"\bwhat are\b",
    r"\bhow does\b",
    r"\bhow do\b",
    r"היי",
    r"שלום",
    r"בבקשה",
    r"תגיד לי",
    r"אפשר לבדוק",
    r"אפשר",
    r"תבדוק לי",
    r"תמצא לי",
    r"מה זה",
    r"איך עובד",
)
_FILLER_RE = re.compile("|".join(_CONVERSATIONAL_FILLERS), re.IGNORECASE)

_KNOWN_SERVICES: tuple[str, ...] = (
    "ops-agent-service",
    "mcp-server-service",
    "notification-service",
    "scheduler-service",
    "search-service",
    "audit-service",
    "auth-service",
    "hitl-service",
    "rag-service",
    "api-gateway",
)

_EXPLICIT_SERVICE_RE = re.compile(r"\b(?:service|service_name)\s*[:=]\s*([a-zA-Z0-9_-]+)", re.IGNORECASE)
_EXPLICIT_DATE_RE = re.compile(r"\b(?:date|date_range)\s*[:=]\s*([a-zA-Z0-9_:-]+)", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

_DATE_PHRASES: tuple[tuple[str, str], ...] = (
    (r"\blast\s+24\s*h(?:ours?)?\b|ב-?24\s+שעות\s+האחרונות", "last_24h"),
    (r"\blast\s+7\s+days?\b|\blast\s+week\b|השבוע\s+האחרון", "last_7d"),
    (r"\blast\s+30\s+days?\b|\blast\s+month\b|בחודש\s+האחרון", "last_30d"),
    (r"\byesterday\b|אתמול", "yesterday"),
    (r"\btoday\b|היום", "today"),
)

_TECH_EXPANSIONS: dict[str, str] = {
    "k8s": "kubernetes",
    "hitl": "human in the loop",
    "pr": "pull request",
    "ci": "continuous integration",
    "rag": "retrieval augmented generation",
    "es": "elasticsearch",
    "mcp": "model context protocol",
    "rrf": "reciprocal rank fusion",
    "crag": "corrective rag",
    "tls": "transport layer security",
    "db": "database",
}

_WORD_RE = re.compile(r"[0-9a-zA-Z\u0590-\u05FF_-]+")
_HEBREW_RE = re.compile(r"[\u0590-\u05FF]")


class RewrittenQuery(BaseModel):
    original_query: str
    rewritten_query: str
    expanded_terms: list[str] = Field(default_factory=list)
    extracted_filters: dict[str, str] = Field(default_factory=dict)


class QueryRewriter:
    """Lightweight pre-RRF query rewriter: strips fillers, expands technical terms, extracts filters."""

    def rewrite(self, query: str, *, expand_english_to_hebrew: bool = False) -> RewrittenQuery:
        original = (query or "").strip()
        if not original:
            return RewrittenQuery(original_query=original, rewritten_query=original)

        working = original
        filters: dict[str, str] = {}

        # 1. Extract explicit or implicit service_name filter
        explicit_svc = _EXPLICIT_SERVICE_RE.search(working)
        if explicit_svc:
            filters["service_name"] = explicit_svc.group(1).lower().replace("_", "-")
            working = _EXPLICIT_SERVICE_RE.sub(" ", working)
        else:
            lowered_norm = working.lower().replace("_", "-")
            for svc in _KNOWN_SERVICES:
                if svc in lowered_norm:
                    filters["service_name"] = svc
                    break

        # 2. Extract explicit or relative date_range filter
        explicit_date = _EXPLICIT_DATE_RE.search(working)
        if explicit_date:
            filters["date_range"] = explicit_date.group(1)
            working = _EXPLICIT_DATE_RE.sub(" ", working)
        else:
            iso_match = _ISO_DATE_RE.search(working)
            if iso_match:
                filters["date_range"] = iso_match.group(1)
            else:
                for pattern, label in _DATE_PHRASES:
                    if re.search(pattern, working, re.IGNORECASE):
                        filters["date_range"] = label
                        working = re.sub(pattern, " ", working, flags=re.IGNORECASE)
                        break

        # 3. Strip conversational fillers
        cleaned = _FILLER_RE.sub(" ", working)
        cleaned = re.sub(r"[?!.,;:]+", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned:
            cleaned = original

        # 4. Expand known technical acronyms not already present
        tokens = [tok.lower() for tok in _WORD_RE.findall(cleaned)]
        cleaned_lower = cleaned.lower()
        expanded_terms: list[str] = []
        for tok in dict.fromkeys(tokens):
            expansion = _TECH_EXPANSIONS.get(tok)
            if expansion and expansion not in cleaned_lower:
                expanded_terms.append(expansion)

        final_query = cleaned
        if expanded_terms:
            final_query = f"{cleaned} {' '.join(expanded_terms)}".strip()

        # 5. Bilingual Hebrew <-> English DevOps/Cloud/AI query expansion
        if _HEBREW_RE.search(final_query) or expand_english_to_hebrew:
            bilingual_query = expand_bilingual_query(final_query)
            if bilingual_query != final_query and bilingual_query.startswith(final_query):
                bilingual_added = bilingual_query[len(final_query) :].strip().split()
                for term in bilingual_added:
                    if term not in expanded_terms:
                        expanded_terms.append(term)
            final_query = bilingual_query

        return RewrittenQuery(
            original_query=original,
            rewritten_query=final_query,
            expanded_terms=expanded_terms,
            extracted_filters=filters,
        )

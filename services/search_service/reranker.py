import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from shared.schemas import HybridSearchResponse

_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u0590-\u05FF_]{2,}")

CRAG_HIGH_THRESHOLD = 0.72
CRAG_LOW_THRESHOLD = 0.40


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


class Citation(BaseModel):
    doc_id: str
    title: str
    chunk_index: int = 0
    score: float
    snippet: str


class HybridSearchV2Response(HybridSearchResponse):
    citations: list[Citation] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "high"
    fallback_recommended: bool = False
    max_rerank_score: float = 0.0
    rewritten_query: str | None = None
    extracted_filters: dict[str, str] = Field(default_factory=dict)


class PostRRFReranker:
    """Post-RRF Reranker: takes top-15 RRF candidates, re-scores relevance, returns top-5 with citations."""

    def __init__(self, max_candidates: int = 15, default_top_n: int = 5) -> None:
        self.max_candidates = max_candidates
        self.default_top_n = default_top_n

    def score_candidate(
        self,
        query: str,
        candidate: dict[str, Any],
        max_rrf: float,
    ) -> float:
        query_tokens = list(dict.fromkeys(_tokenize(query)))
        title = str(candidate.get("title", ""))
        snippet = str(candidate.get("snippet", ""))
        title_tokens = set(_tokenize(title))
        body_tokens = title_tokens | set(_tokenize(snippet))

        if query_tokens:
            term_coverage = sum(1 for tok in query_tokens if tok in body_tokens) / len(query_tokens)
            title_boost = sum(1 for tok in query_tokens if tok in title_tokens) / len(query_tokens)
        else:
            term_coverage = 0.0
            title_boost = 0.0

        combined_lower = f"{title} {snippet}".lower()
        query_lower = query.strip().lower()
        phrase_bonus = 1.0 if (query_lower and query_lower in combined_lower) else 0.0
        if phrase_bonus == 0.0 and len(query_tokens) >= 2:
            bigrams = [f"{query_tokens[i]} {query_tokens[i + 1]}" for i in range(len(query_tokens) - 1)]
            matched_bigrams = sum(1 for bg in bigrams if bg in combined_lower)
            phrase_bonus = matched_bigrams / len(bigrams)

        rrf_score = float(candidate.get("rrf_score", 0.0))
        rrf_norm = (rrf_score / max_rrf) if max_rrf > 0 else 0.0
        lexical_signal = term_coverage + title_boost + phrase_bonus
        if query_tokens and lexical_signal == 0.0:
            rrf_norm *= 0.5

        combined = (
            0.45 * rrf_norm
            + 0.30 * term_coverage
            + 0.15 * title_boost
            + 0.10 * phrase_bonus
        )
        return round(min(1.0, max(0.0, combined)), 6)

    @staticmethod
    def evaluate_crag(
        citations: list[Citation],
    ) -> tuple[Literal["high", "medium", "low"], bool, float]:
        """Classify retrieval confidence using CRAG thresholds and signal fallback when low."""
        if not citations:
            return "low", True, 0.0
        max_score = round(max(float(c.score) for c in citations), 6)
        if max_score >= CRAG_HIGH_THRESHOLD:
            return "high", False, max_score
        if max_score < CRAG_LOW_THRESHOLD:
            return "low", True, max_score
        return "medium", False, max_score

    def rerank(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        max_candidates: int | None = None,
        top_n: int | None = None,
    ) -> tuple[list[dict[str, Any]], list[Citation]]:
        """Take top-K RRF candidates (default 15), re-score, and return top-N with structured Citations."""
        cap = max_candidates if max_candidates is not None else self.max_candidates
        limit = top_n if top_n is not None else self.default_top_n

        if not candidates:
            return [], []

        rrf_pool = sorted(
            candidates,
            key=lambda item: (-float(item.get("rrf_score", 0.0)), str(item.get("doc_id", ""))),
        )[:cap]

        max_rrf = max(float(item.get("rrf_score", 0.0)) for item in rrf_pool)
        scored_pool: list[dict[str, Any]] = []
        for item in rrf_pool:
            rerank_score = self.score_candidate(query=query, candidate=item, max_rrf=max_rrf)
            enriched = dict(item)
            enriched["rerank_score"] = rerank_score
            scored_pool.append(enriched)

        scored_pool.sort(
            key=lambda item: (
                -float(item["rerank_score"]),
                -float(item.get("rrf_score", 0.0)),
                str(item.get("doc_id", "")),
            )
        )
        selected = scored_pool[:limit]
        citations = [
            Citation(
                doc_id=str(item["doc_id"]),
                title=str(item.get("title") or item["doc_id"]),
                chunk_index=int(item.get("chunk_index", 0)),
                score=float(item["rerank_score"]),
                snippet=str(item.get("snippet", ""))[:240],
            )
            for item in selected
        ]
        return selected, citations

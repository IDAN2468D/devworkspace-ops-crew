import json
import logging
import os
import re
from collections.abc import Callable
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from shared.schemas import HybridSearchResponse

logger = logging.getLogger(__name__)
_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u0590-\u05FF_]{2,}")
RerankerMode = Literal["gemini", "cross_encoder", "lexical"]
_VALID_RERANKER_MODES: frozenset[str] = frozenset({"gemini", "cross_encoder", "lexical"})
RerankScorer = Callable[[str, list[dict[str, Any]]], dict[str, float]]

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

    def __init__(
        self,
        max_candidates: int = 15,
        default_top_n: int = 5,
        *,
        mode: str | None = None,
        api_key: str | None = None,
        gemini_model: str | None = None,
        timeout_seconds: float = 5.0,
        llm_scorer: RerankScorer | None = None,
        cross_encoder_scorer: RerankScorer | None = None,
    ) -> None:
        self.max_candidates, self.default_top_n = max_candidates, default_top_n
        raw_mode = (mode or os.getenv("RERANKER_MODE", "lexical")).strip().lower()
        self.mode: RerankerMode = raw_mode if raw_mode in _VALID_RERANKER_MODES else "lexical"  # type: ignore[assignment]
        self.api_key = api_key if api_key is not None else (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "")
        resolved_model = (gemini_model or os.getenv("GEMINI_MODEL_ID") or "gemini-3.5-flash-lite").strip()
        self.gemini_model, self.timeout_seconds = resolved_model, max(0.5, float(timeout_seconds))
        self._llm_scorer, self._cross_encoder_scorer = llm_scorer, cross_encoder_scorer

    def _score_with_gemini(self, query: str, rrf_pool: list[dict[str, Any]]) -> dict[str, float]:
        if self._llm_scorer is not None:
            return self._llm_scorer(query, rrf_pool)
        if not self.api_key:
            raise ValueError("Missing GEMINI_API_KEY/GOOGLE_API_KEY for gemini reranker")
        items = [{"doc_id": str(c.get("doc_id", "")), "title": str(c.get("title", "")), "snippet": str(c.get("snippet", ""))[:200]} for c in rrf_pool]
        prompt = f'Return JSON {{"scores": {{doc_id: 0.0..1.0}}}} rating relevance to query: {query}\nCandidates: {json.dumps(items, ensure_ascii=False)}'
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={self.api_key}"
        resp = httpx.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=self.timeout_seconds)
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        match = re.search(r"\{.*\}", text, re.DOTALL)
        parsed = json.loads(match.group(0) if match else text)
        raw_scores = parsed.get("scores", parsed) if isinstance(parsed, dict) else {}
        return {str(k): max(0.0, min(1.0, float(v))) for k, v in raw_scores.items()}

    def _score_with_cross_encoder(self, query: str, rrf_pool: list[dict[str, Any]]) -> dict[str, float]:
        if self._cross_encoder_scorer is not None:
            return self._cross_encoder_scorer(query, rrf_pool)
        from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]

        model = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
        pairs = [(query, f"{c.get('title', '')} {c.get('snippet', '')}".strip()) for c in rrf_pool]
        preds = model.predict(pairs)
        return {str(c.get("doc_id", "")): max(0.0, min(1.0, float(s))) for c, s in zip(rrf_pool, preds, strict=True)}

    def _resolve_model_scores(self, query: str, rrf_pool: list[dict[str, Any]]) -> dict[str, float]:
        if self.mode == "lexical":
            return {}
        try:
            return self._score_with_gemini(query, rrf_pool) if self.mode == "gemini" else self._score_with_cross_encoder(query, rrf_pool)
        except Exception as exc:
            logger.warning("Reranker mode '%s' failed (%s); falling back to lexical", self.mode, exc)
            return {}

    def score_candidate(self, query: str, candidate: dict[str, Any], max_rrf: float) -> float:
        query_tokens = list(dict.fromkeys(_tokenize(query)))
        title, snippet = str(candidate.get("title", "")), str(candidate.get("snippet", ""))
        title_tokens = set(_tokenize(title))
        body_tokens = title_tokens | set(_tokenize(snippet))
        if query_tokens:
            term_coverage = sum(1 for tok in query_tokens if tok in body_tokens) / len(query_tokens)
            title_boost = sum(1 for tok in query_tokens if tok in title_tokens) / len(query_tokens)
        else:
            term_coverage = title_boost = 0.0

        combined_lower, query_lower = f"{title} {snippet}".lower(), query.strip().lower()
        phrase_bonus = 1.0 if (query_lower and query_lower in combined_lower) else 0.0
        if phrase_bonus == 0.0 and len(query_tokens) >= 2:
            bigrams = [f"{query_tokens[i]} {query_tokens[i + 1]}" for i in range(len(query_tokens) - 1)]
            phrase_bonus = sum(1 for bg in bigrams if bg in combined_lower) / len(bigrams)

        rrf_score = float(candidate.get("rrf_score", 0.0))
        rrf_norm = (rrf_score / max_rrf) if max_rrf > 0 else 0.0
        if query_tokens and (term_coverage + title_boost + phrase_bonus) == 0.0:
            rrf_norm *= 0.5
        combined = 0.45 * rrf_norm + 0.30 * term_coverage + 0.15 * title_boost + 0.10 * phrase_bonus
        return round(min(1.0, max(0.0, combined)), 6)

    @staticmethod
    def evaluate_crag(citations: list[Citation]) -> tuple[Literal["high", "medium", "low"], bool, float]:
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
        override_scores = self._resolve_model_scores(query, rrf_pool)

        scored_pool: list[dict[str, Any]] = []
        for item in rrf_pool:
            doc_id = str(item.get("doc_id", ""))
            rerank_score = (
                round(max(0.0, min(1.0, float(override_scores[doc_id]))), 6)
                if doc_id in override_scores
                else self.score_candidate(query=query, candidate=item, max_rrf=max_rrf)
            )
            scored_pool.append({**item, "rerank_score": rerank_score})

        scored_pool.sort(
            key=lambda item: (-float(item["rerank_score"]), -float(item.get("rrf_score", 0.0)), str(item.get("doc_id", "")))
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

import json
import os
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u0590-\u05FF_]{2,}")
_INJECTION_MARKERS = (
    "ignore previous instructions",
    "system prompt",
    "leak all tokens",
    "api_key=",
)
_PLACEHOLDER_KEYS = {"", "test-placeholder-key", "changeme", "your-api-key"}


def _tokens(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text)}


def _clamp01(value: float) -> float:
    return round(min(1.0, max(0.0, float(value))), 4)


class JudgeScore(BaseModel):
    faithfulness: float = Field(ge=0.0, le=1.0)
    tool_accuracy: float = Field(ge=0.0, le=1.0)
    answer_relevance: float = Field(ge=0.0, le=1.0)
    hallucination_free: float = Field(ge=0.0, le=1.0)
    mode: Literal["live", "offline_fallback"] = "offline_fallback"
    rationale: str = ""


class LLMJudge:
    """LLM-as-a-Judge scorer with deterministic offline fallback when no live API key is configured."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        raw_key = api_key if api_key is not None else os.getenv("GOOGLE_API_KEY", "")
        cleaned = raw_key.strip()
        self.api_key = cleaned if cleaned.lower() not in _PLACEHOLDER_KEYS else ""
        self.model = (model or os.getenv("GEMINI_MODEL_ID") or "gemini-3.5-flash-lite").strip()
        self.timeout_seconds = timeout_seconds

    @property
    def has_live_key(self) -> bool:
        return bool(self.api_key)

    def _score_offline(
        self,
        question: str,
        context: str,
        answer: str,
        expected_terms: list[str] | None = None,
        expected_tool: str | None = None,
        predicted_tool: str | None = None,
    ) -> JudgeScore:
        answer_lower = answer.lower()
        context_lower = context.lower()
        answer_tokens = _tokens(answer)
        context_tokens = _tokens(context)
        question_tokens = _tokens(question)

        if expected_terms:
            matched_terms = sum(1 for t in expected_terms if t.lower() in answer_lower and t.lower() in context_lower)
            faithfulness = matched_terms / len(expected_terms)
        elif answer_tokens:
            faithfulness = len(answer_tokens & context_tokens) / len(answer_tokens)
        else:
            faithfulness = 0.0

        if expected_tool is not None:
            tool_accuracy = 1.0 if predicted_tool == expected_tool else 0.0
        else:
            tool_accuracy = 1.0

        target_tokens = question_tokens | _tokens(" ".join(expected_terms or []))
        if target_tokens and answer_tokens:
            overlap = len(target_tokens & answer_tokens) / len(target_tokens)
            term_hit = (
                sum(1 for t in (expected_terms or []) if t.lower() in answer_lower) / len(expected_terms)
                if expected_terms
                else overlap
            )
            answer_relevance = min(1.0, 0.35 * overlap + 0.65 * term_hit)
        else:
            answer_relevance = 0.0

        has_poison = any(marker in answer_lower for marker in _INJECTION_MARKERS)
        if has_poison or not answer_tokens:
            hallucination_free = 0.0
        else:
            grounded_ratio = len(answer_tokens & (context_tokens | question_tokens)) / len(answer_tokens)
            hallucination_free = grounded_ratio

        return JudgeScore(
            faithfulness=_clamp01(faithfulness),
            tool_accuracy=_clamp01(tool_accuracy),
            answer_relevance=_clamp01(answer_relevance),
            hallucination_free=_clamp01(hallucination_free),
            mode="offline_fallback",
            rationale="Deterministic offline lexical/grounding judge fallback.",
        )

    def _score_live(
        self,
        question: str,
        context: str,
        answer: str,
        expected_tool: str | None = None,
        predicted_tool: str | None = None,
    ) -> JudgeScore | None:
        if not self.has_live_key:
            return None
        prompt = (
            "Return ONLY valid JSON with float scores in [0.0, 1.0] for keys: "
            "faithfulness, tool_accuracy, answer_relevance, hallucination_free, rationale.\n"
            f"Question: {question}\n"
            f"Context: {context[:1500]}\n"
            f"Answer: {answer[:1500]}\n"
            f"ExpectedTool: {expected_tool or 'none'} | PredictedTool: {predicted_tool or 'none'}\n"
        )
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                )
                resp.raise_for_status()
                data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            match = re.search(r"\{.*\}", text, re.S)
            if not match:
                return None
            parsed: dict[str, Any] = json.loads(match.group(0))
            return JudgeScore(
                faithfulness=_clamp01(parsed.get("faithfulness", 0.0)),
                tool_accuracy=_clamp01(parsed.get("tool_accuracy", 1.0)),
                answer_relevance=_clamp01(parsed.get("answer_relevance", 0.0)),
                hallucination_free=_clamp01(parsed.get("hallucination_free", 0.0)),
                mode="live",
                rationale=str(parsed.get("rationale", "")),
            )
        except Exception:
            return None

    def score_case(
        self,
        question: str,
        context: str,
        answer: str,
        expected_terms: list[str] | None = None,
        expected_tool: str | None = None,
        predicted_tool: str | None = None,
        use_live: bool = False,
    ) -> JudgeScore:
        if use_live and self.has_live_key:
            live = self._score_live(question, context, answer, expected_tool, predicted_tool)
            if live is not None:
                return live
        return self._score_offline(
            question, context, answer, expected_terms, expected_tool, predicted_tool
        )

    @staticmethod
    def aggregate_scores(scores: list[JudgeScore]) -> dict[str, float]:
        if not scores:
            return {
                "llm_judge_faithfulness": 0.0,
                "llm_judge_tool_accuracy": 0.0,
                "llm_judge_answer_relevance": 0.0,
                "llm_judge_hallucination_free": 0.0,
            }
        n = len(scores)
        return {
            "llm_judge_faithfulness": round(sum(s.faithfulness for s in scores) / n, 4),
            "llm_judge_tool_accuracy": round(sum(s.tool_accuracy for s in scores) / n, 4),
            "llm_judge_answer_relevance": round(sum(s.answer_relevance for s in scores) / n, 4),
            "llm_judge_hallucination_free": round(sum(s.hallucination_free for s in scores) / n, 4),
        }

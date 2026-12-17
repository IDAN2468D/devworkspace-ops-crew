from __future__ import annotations

import logging
import os
from typing import Any

from pydantic import BaseModel, Field

from services.ops_agent_service.consensus_critics import (
    ConsensusDomain,
    CriticLLMHook,
    build_lightweight_llm_critic,
    critique_deterministic,
)

try:
    from shared.schemas_phase10 import ConsensusVerdict
except ImportError:

    class ConsensusVerdict(BaseModel):
        domain: ConsensusDomain
        hypothesis: str
        critic_objections: list[str] = Field(default_factory=list)
        confidence_score: float = Field(ge=0.0, le=1.0)
        approved_for_alert: bool
        evidence_refs: list[str] = Field(default_factory=list)


logger = logging.getLogger(__name__)
VALID_DOMAINS = frozenset({"sre", "finance", "security", "release"})
DEFAULT_MIN_CONFIDENCE = 0.65


def get_default_min_confidence() -> float:
    raw = os.getenv("CONSENSUS_MIN_CONFIDENCE", str(DEFAULT_MIN_CONFIDENCE)).strip()
    try:
        return max(0.0, min(1.0, float(raw)))
    except ValueError:
        return DEFAULT_MIN_CONFIDENCE


class AdversarialConsensusEngine:
    """Pairs a Proposer hypothesis with a deterministic (or lightweight LLM) Critic across 4 domains."""

    def __init__(
        self,
        min_confidence: float | None = None,
        critic_hook: CriticLLMHook | None = None,
        domain: ConsensusDomain | None = None,
    ) -> None:
        if domain is not None and domain not in VALID_DOMAINS:
            raise ValueError(f"Unsupported consensus domain: {domain!r}. Expected one of {sorted(VALID_DOMAINS)}.")
        threshold = get_default_min_confidence() if min_confidence is None else float(min_confidence)
        self.min_confidence = max(0.0, min(1.0, threshold))
        self.critic_hook = critic_hook
        self.default_domain = domain

    @staticmethod
    def _clean_evidence(evidence_refs: list[str] | None) -> list[str]:
        if not evidence_refs:
            return []
        seen: set[str] = set()
        cleaned: list[str] = []
        for ref in evidence_refs:
            item = str(ref).strip()
            if item and item not in seen:
                seen.add(item)
                cleaned.append(item)
        return cleaned

    def _critique_deterministic(
        self,
        domain: ConsensusDomain,
        hypothesis: str,
        evidence: list[str],
        context: dict[str, Any],
    ) -> tuple[list[str], float]:
        return critique_deterministic(domain, hypothesis, evidence, context)

    def evaluate(
        self,
        domain: ConsensusDomain | None = None,
        hypothesis: str = "",
        evidence_refs: list[str] | None = None,
        context: dict[str, Any] | None = None,
        use_live: bool = False,
    ) -> ConsensusVerdict:
        resolved_domain = domain if domain is not None else self.default_domain
        if resolved_domain not in VALID_DOMAINS:
            raise ValueError(
                f"Unsupported consensus domain: {resolved_domain!r}. Expected one of {sorted(VALID_DOMAINS)}."
            )

        evidence = self._clean_evidence(evidence_refs)
        ctx = dict(context or {})
        objections, confidence = self._critique_deterministic(resolved_domain, hypothesis, evidence, ctx)

        hook = self.critic_hook if self.critic_hook is not None else (build_lightweight_llm_critic() if use_live else None)
        if use_live and hook is not None:
            try:
                live = hook(resolved_domain, hypothesis, evidence, ctx)
                if isinstance(live, dict):
                    if "critic_objections" in live:
                        objections = [str(o) for o in live["critic_objections"]]
                    if "confidence_score" in live:
                        confidence = round(max(0.0, min(1.0, float(live["confidence_score"]))), 3)
                    if "evidence_refs" in live:
                        evidence = self._clean_evidence(live["evidence_refs"])
            except Exception as exc:
                logger.warning("Live critic hook failed, using deterministic fallback: %s", exc)

        return ConsensusVerdict(
            domain=resolved_domain,
            hypothesis=hypothesis.strip(),
            critic_objections=objections,
            confidence_score=confidence,
            approved_for_alert=confidence >= self.min_confidence,
            evidence_refs=evidence,
        )


__all__ = [
    "AdversarialConsensusEngine",
    "ConsensusDomain",
    "ConsensusVerdict",
    "CriticLLMHook",
    "DEFAULT_MIN_CONFIDENCE",
    "VALID_DOMAINS",
    "build_lightweight_llm_critic",
    "get_default_min_confidence",
]

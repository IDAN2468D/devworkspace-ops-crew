from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field

try:
    from shared.schemas_phase10 import ConsensusVerdict
except ImportError:

    class ConsensusVerdict(BaseModel):
        domain: Literal["sre", "finance"]
        hypothesis: str
        critic_objections: list[str] = Field(default_factory=list)
        confidence_score: float = Field(ge=0.0, le=1.0)
        approved_for_alert: bool
        evidence_refs: list[str] = Field(default_factory=list)


logger = logging.getLogger(__name__)
VALID_DOMAINS = frozenset({"sre", "finance"})
DEFAULT_MIN_CONFIDENCE = 0.65
CriticLLMHook = Callable[[str, str, list[str], dict[str, Any]], dict[str, Any] | None]

_SRE_SIGNAL_RE = re.compile(
    r"\b(error|latency|oom|crash|pod|cpu|memory|commit|deploy|timeout|5xx|alert|db|redis|kafka|service|incident|restart)\b",
    re.I,
)
_SRE_CAUSAL_RE = re.compile(r"\b(root\s+cause|caused\s+by|definitely|100%|guaranteed|confirmed\s+bug)\b", re.I)
_SRE_EVIDENCE_RE = re.compile(r"(log:|metric:|trace:|commit:|pr:|alert:|runbook:|grafana:|https?://|sha[:=]|#[0-9]+|pod/)", re.I)
_FINANCE_SPEC_RE = re.compile(
    r"\b(guaranteed|certain\s+profit|risk[- ]free|all[- ]in|100%|will\s+skyrocket|crash\s+tomorrow|sure\s+thing)\b",
    re.I,
)
_FINANCE_EVIDENCE_RE = re.compile(r"(tiingo:|sec:|filing:|quote:|ledger:|receipt:|cashflow:|statement:|coupler:|https?://|invoice:)", re.I)
_QUANT_RE = re.compile(r"(\d+(?:\.\d+)?%|\$\d+|\d+\s?(?:ms|s|mb|gb|usd|ils|bps))", re.I)
_HIGH_IMPACT_RE = re.compile(r"\b(critical|outage|sev1|p0|buy|sell|liquidate|breach|anomaly|fraud|rollback)\b", re.I)


def get_default_min_confidence() -> float:
    raw = os.getenv("CONSENSUS_MIN_CONFIDENCE", str(DEFAULT_MIN_CONFIDENCE)).strip()
    try:
        return max(0.0, min(1.0, float(raw)))
    except ValueError:
        return DEFAULT_MIN_CONFIDENCE


class AdversarialConsensusEngine:
    """Pairs a Proposer hypothesis with a deterministic (or live LLM) Critic for SRE and Finance."""

    def __init__(self, min_confidence: float | None = None, critic_hook: CriticLLMHook | None = None) -> None:
        threshold = get_default_min_confidence() if min_confidence is None else float(min_confidence)
        self.min_confidence = max(0.0, min(1.0, threshold))
        self.critic_hook = critic_hook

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
        domain: Literal["sre", "finance"],
        hypothesis: str,
        evidence: list[str],
        context: dict[str, Any],
    ) -> tuple[list[str], float]:
        objections: list[str] = []
        text = hypothesis.strip()
        if not text:
            return ["Hypothesis is empty or missing."], 0.0

        structured_re = _SRE_EVIDENCE_RE if domain == "sre" else _FINANCE_EVIDENCE_RE
        verified_count = sum(1 for ref in evidence if structured_re.search(ref))

        if not evidence:
            score = 0.25
            objections.append("No supporting evidence references provided for claim.")
        elif len(evidence) == 1:
            score = 0.68 if verified_count >= 1 else 0.56
            if _HIGH_IMPACT_RE.search(text):
                objections.append("Single evidence reference is insufficient to corroborate high-impact claim.")
                score -= 0.14
        else:
            score = min(0.92, 0.76 + 0.05 * (len(evidence) - 1))
            if verified_count > 0:
                score = min(0.96, score + 0.04)

        if domain == "sre":
            if _SRE_SIGNAL_RE.search(text) and _QUANT_RE.search(text):
                score += 0.04
            if _SRE_CAUSAL_RE.search(text) and len(evidence) < 2:
                objections.append("Causal root-cause claim lacks multi-source corroboration.")
                score -= 0.18
            if evidence and verified_count == 0:
                objections.append("SRE evidence references lack structured telemetry/log/commit identifiers.")
                score -= 0.12
        else:
            if _QUANT_RE.search(text):
                score += 0.04
            if _FINANCE_SPEC_RE.search(text):
                objections.append("Speculative or unhedged financial assertion detected.")
                score -= 0.28
            if evidence and verified_count == 0 and not _QUANT_RE.search(text):
                objections.append("Financial claim lacks verifiable market or ledger evidence.")
                score -= 0.16

        contradictions = context.get("contradicting_evidence") or []
        if contradictions:
            objections.append(f"Contradicting evidence present ({len(contradictions)} item(s)).")
            score -= min(0.45, 0.22 * len(contradictions))

        return objections, round(max(0.0, min(1.0, score)), 3)

    def evaluate(
        self,
        domain: Literal["sre", "finance"],
        hypothesis: str,
        evidence_refs: list[str] | None = None,
        context: dict[str, Any] | None = None,
        use_live: bool = False,
    ) -> ConsensusVerdict:
        if domain not in VALID_DOMAINS:
            raise ValueError(f"Unsupported consensus domain: {domain!r}. Expected one of {sorted(VALID_DOMAINS)}.")

        evidence = self._clean_evidence(evidence_refs)
        ctx = dict(context or {})
        objections, confidence = self._critique_deterministic(domain, hypothesis, evidence, ctx)

        if use_live and self.critic_hook is not None:
            try:
                live = self.critic_hook(domain, hypothesis, evidence, ctx)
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
            domain=domain,
            hypothesis=hypothesis.strip(),
            critic_objections=objections,
            confidence_score=confidence,
            approved_for_alert=confidence >= self.min_confidence,
            evidence_refs=evidence,
        )

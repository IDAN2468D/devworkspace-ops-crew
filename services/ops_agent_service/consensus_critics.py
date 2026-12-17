"""Deterministic domain critics (sre, finance, security, release) and lightweight LLM critic hook."""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from typing import Any, Literal

logger = logging.getLogger(__name__)
ConsensusDomain = Literal["sre", "finance", "security", "release"]
CriticLLMHook = Callable[[str, str, list[str], dict[str, Any]], dict[str, Any] | None]

_SRE_SIGNAL_RE = re.compile(r"\b(error|latency|oom|crash|pod|cpu|memory|commit|deploy|timeout|5xx|alert|db|redis|kafka|service|incident|restart)\b", re.I)
_SRE_CAUSAL_RE = re.compile(r"\b(root\s+cause|caused\s+by|definitely|100%|guaranteed|confirmed\s+bug)\b", re.I)
_FINANCE_SPEC_RE = re.compile(r"\b(guaranteed|certain\s+profit|risk[- ]free|all[- ]in|100%|will\s+skyrocket|crash\s+tomorrow|sure\s+thing)\b", re.I)
_CVE_ID_RE = re.compile(r"\bCVE-\d{4}-[A-Z0-9_-]{2,}\b", re.I)
_FALSE_GREEN_RE = re.compile(r"\b(clean|safe|no\s+vulnerabilit|zero\s+cve|all\s+clear|no\s+issues|false\s+green|verified\s+safe)\b", re.I)
_QUANT_RE = re.compile(r"(\d+(?:\.\d+)?%|\$\d+|\d+\s?(?:ms|s|mb|gb|usd|ils|bps))", re.I)
_HIGH_IMPACT_RE = re.compile(r"\b(critical|outage|sev1|p0|buy|sell|liquidate|breach|anomaly|fraud|rollback|cve|release|promote)\b", re.I)
_REACHABILITY_TIERS = frozenset({"internet_unauth", "internet_auth", "internal", "unused_image"})
_HIGH_RISK_LEVELS = frozenset({"HIGH", "CRITICAL"})
_EVIDENCE_PATTERNS: dict[ConsensusDomain, re.Pattern[str]] = {
    "sre": re.compile(r"(log:|metric:|trace:|commit:|pr:|alert:|runbook:|grafana:|https?://|sha[:=]|#[0-9]+|pod/)", re.I),
    "finance": re.compile(r"(tiingo:|sec:|filing:|quote:|ledger:|receipt:|cashflow:|statement:|coupler:|https?://|invoice:)", re.I),
    "security": re.compile(r"(cve:|osv:|sarif:|sbom:|ingress:|file:|pkg:|trivy:|semgrep:|https?://|requirements\.txt|dockerfile|ingress\.yaml|\.py\b)", re.I),
    "release": re.compile(r"(ci:|tests?:|pytest:|evals?:|canary:|metric:|prometheus:|security:|tag:|sha[:=]|https?://)", re.I),
}


def _critique_security(text: str, evidence: list[str], verified: int, ctx: dict[str, Any], score: float) -> tuple[list[str], float]:
    objections: list[str] = []
    combined = " ".join([text, *evidence])
    tier = str(ctx.get("reachability_tier") or "").strip().lower()
    if not tier:
        tier = next((t for t in _REACHABILITY_TIERS if t in combined.lower()), "")

    partial = bool(ctx.get("partial_failure") or ctx.get("scan_error"))
    if partial:
        objections.append("Partial or failed security scan cannot be certified clean (Never-fake-green).")
        score = min(score, 0.25)
    if _FALSE_GREEN_RE.search(text) and (not evidence or verified == 0 or partial):
        objections.append("Blocked potential false-green security claim lacking verified scan evidence.")
        score = min(score, 0.20)
    if not (_CVE_ID_RE.search(str(ctx.get("cve_id") or "")) or _CVE_ID_RE.search(combined)) and not _FALSE_GREEN_RE.search(text):
        objections.append("Security claim is missing a valid CVE identifier (CVE-YYYY-...).")
        score -= 0.22
    if tier not in _REACHABILITY_TIERS:
        objections.append("Security claim lacks a valid reachability_tier classification.")
        score -= 0.20
    elif tier == "unused_image":
        objections.append("Finding resides in unused_image reachability tier; patch priority not justified.")
        score -= 0.35
    has_pkg_file = bool(
        ctx.get("root_cause_file") or ctx.get("package_name")
        or any(re.search(r"(file:|pkg:|requirements\.txt|dockerfile|\.py\b|\.yaml\b|ingress)", r, re.I) for r in evidence)
    )
    if not has_pkg_file:
        objections.append("Security claim lacks vulnerable file or package evidence.")
        score -= 0.22
    if evidence and verified == 0:
        objections.append("Security evidence references lack structured CVE/OSV/file/ingress identifiers.")
        score -= 0.14
    return objections, score


def _critique_release(text: str, evidence: list[str], verified: int, ctx: dict[str, Any], score: float) -> tuple[list[str], float]:
    objections: list[str] = []
    open_crit = max(int(ctx.get("open_critical_cves") or 0), len(ctx.get("open_critical_cve_ids") or []))
    if open_crit > 0:
        objections.append(f"Release blocked: {open_crit} open critical CVE(s) present.")
        score = min(score, 0.15)

    ci_green = ctx.get("ci_green") if ctx.get("ci_green") is not None else ctx.get("tests_passed")
    if ci_green is False:
        objections.append("CI/test suite is not green; release cannot proceed.")
        score -= 0.45
    elif ci_green is None and not any(re.search(r"(ci:|tests?:|pytest:)", r, re.I) for r in evidence):
        objections.append("Missing CI green status verification evidence.")
        score -= 0.25

    evals_ok, eval_rate = ctx.get("evals_passed"), ctx.get("eval_pass_rate")
    min_eval = float(ctx.get("min_eval_pass_rate", 0.95))
    if evals_ok is False or (eval_rate is not None and float(eval_rate) < min_eval):
        objections.append("Evaluation pass rate failed release quality gate.")
        score -= 0.40
    elif evals_ok is None and eval_rate is None and not any(re.search(r"evals?:", r, re.I) for r in evidence):
        objections.append("Missing evaluation pass-rate evidence for release.")
        score -= 0.22

    err_rate, p95_ms = ctx.get("error_rate_5xx"), ctx.get("p95_latency_ms")
    canary_breach = (
        ctx.get("canary_healthy") is False
        or (err_rate is not None and float(err_rate) > float(ctx.get("max_error_rate", 0.05)))
        or (p95_ms is not None and float(p95_ms) > float(ctx.get("max_p95_ms", 1000.0)))
    )
    if canary_breach:
        objections.append("Post-deploy canary metrics breached SLO thresholds.")
        score -= 0.45
    elif (ctx.get("stage") == "canary" or "canary" in text.lower()) and ctx.get("canary_healthy") is None and err_rate is None:
        if not any(re.search(r"(canary:|metric:|prometheus:)", r, re.I) for r in evidence):
            objections.append("Missing canary health metrics evidence.")
            score -= 0.25

    if int(ctx.get("open_high_hitl") or 0) > 0 or int(ctx.get("dlq_count") or 0) > 0:
        objections.append("Open HIGH-risk HITL items or non-empty DLQ block release.")
        score -= 0.35
    if evidence and verified == 0:
        objections.append("Release evidence references lack structured CI/eval/canary identifiers.")
        score -= 0.14
    return objections, score


def critique_deterministic(
    domain: ConsensusDomain, hypothesis: str, evidence: list[str], context: dict[str, Any]
) -> tuple[list[str], float]:
    """Run deterministic domain-specific critique returning (objections, confidence_score)."""
    objections: list[str] = []
    text = hypothesis.strip()
    if not text:
        return ["Hypothesis is empty or missing."], 0.0

    verified = sum(1 for ref in evidence if _EVIDENCE_PATTERNS[domain].search(ref))
    if not evidence:
        score = 0.25
        objections.append("No supporting evidence references provided for claim.")
    elif len(evidence) == 1:
        score = 0.68 if verified >= 1 else 0.56
        if _HIGH_IMPACT_RE.search(text):
            objections.append("Single evidence reference is insufficient to corroborate high-impact claim.")
            score -= 0.14
    else:
        score = min(0.92, 0.76 + 0.05 * (len(evidence) - 1))
        if verified > 0:
            score = min(0.96, score + 0.04)

    if domain == "sre":
        if _SRE_SIGNAL_RE.search(text) and _QUANT_RE.search(text):
            score += 0.04
        if _SRE_CAUSAL_RE.search(text) and len(evidence) < 2:
            objections.append("Causal root-cause claim lacks multi-source corroboration.")
            score -= 0.18
        if evidence and verified == 0:
            objections.append("SRE evidence references lack structured telemetry/log/commit identifiers.")
            score -= 0.12
    elif domain == "finance":
        if _QUANT_RE.search(text):
            score += 0.04
        if _FINANCE_SPEC_RE.search(text):
            objections.append("Speculative or unhedged financial assertion detected.")
            score -= 0.28
        if evidence and verified == 0 and not _QUANT_RE.search(text):
            objections.append("Financial claim lacks verifiable market or ledger evidence.")
            score -= 0.16
    elif domain == "security":
        extra, score = _critique_security(text, evidence, verified, context, score)
        objections.extend(extra)
    elif domain == "release":
        extra, score = _critique_release(text, evidence, verified, context, score)
        objections.extend(extra)

    contradictions = context.get("contradicting_evidence") or []
    if contradictions:
        objections.append(f"Contradicting evidence present ({len(contradictions)} item(s)).")
        score -= min(0.45, 0.22 * len(contradictions))
    return objections, round(max(0.0, min(1.0, score)), 3)


def build_lightweight_llm_critic(model_id: str = "gemini-3.5-flash-lite") -> CriticLLMHook:
    """Build an optional LLM critic hook gated by ENABLE_LLM_CRITIC=true and HIGH/CRITICAL risk."""

    def _hook(domain: str, hypothesis: str, evidence: list[str], context: dict[str, Any]) -> dict[str, Any] | None:
        if os.getenv("ENABLE_LLM_CRITIC", "").strip().lower() != "true":
            return None
        risk = str(context.get("risk_level") or context.get("risk") or context.get("severity") or "").strip().upper()
        api_key = os.getenv("GOOGLE_API_KEY", "").strip()
        if risk not in _HIGH_RISK_LEVELS or not api_key:
            return None
        try:
            from google import genai  # type: ignore[import-untyped]

            prompt = f"Adversarial critic ({domain}). JSON: confidence_score, critic_objections.\nH: {hypothesis}\nE: {evidence}\nC: {json.dumps(context, default=str)[:800]}"
            raw = str(getattr(genai.Client(api_key=api_key).models.generate_content(model=model_id, contents=prompt), "text", "") or "").strip()
            match = re.search(r"\{.*\}", raw, re.S)
            parsed = json.loads(match.group(0) if match else raw)
            if isinstance(parsed, dict) and "confidence_score" in parsed:
                return {"confidence_score": float(parsed["confidence_score"]), "critic_objections": [str(x) for x in (parsed.get("critic_objections") or [])]}
        except Exception as exc:
            logger.debug("Lightweight LLM critic (%s) fallback to deterministic: %s", model_id, exc)
        return None

    return _hook

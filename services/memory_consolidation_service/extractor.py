"""Fact distillation from agent_runs/HITL events with strict PII/secret blocking."""

from __future__ import annotations

import re
from typing import Any, cast

from shared.schemas_phase21 import MemoryCategory, MemoryConsolidationBatch, MemoryFact

_VALID_CATEGORIES: frozenset[str] = frozenset({"episodic", "semantic", "procedural", "preference", "decision"})

SENSITIVE_DATA_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|xox[baprs]-[0-9A-Za-z\-]{10,})\b")),
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("SECRET_ASSIGNMENT", re.compile(r"\b(password|passwd|secret|api[_\s-]?key|access[_\s-]?token|סיסמה)\s*[:=]\s*\S+", re.I)),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("IL_ID", re.compile(r"(?:ת\.?ז\.?|ID)\s*[:#-]?\s*\d{8,9}\b", re.I)),
    ("SSN_OR_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


def detect_sensitive_data(text: str) -> list[str]:
    """Return labels of any sensitive PII or secrets found in candidate memory text."""
    candidate = text or ""
    return [label for label, pattern in SENSITIVE_DATA_PATTERNS if pattern.search(candidate)]


def normalize_subject_key(raw: str) -> str:
    """Normalize a subject key for deterministic conflict detection."""
    cleaned = re.sub(r"[^a-zA-Z0-9\u0590-\u05ff_.:-]+", "_", (raw or "general").strip().lower()).strip("_")
    return (cleaned or "general")[:128]


def _coerce_category(value: Any, default: MemoryCategory = "semantic") -> MemoryCategory:
    raw = str(value or default).strip().lower()
    return cast(MemoryCategory, raw) if raw in _VALID_CATEGORIES else default


def _validate_candidate(
    *, tenant_id: str, category: MemoryCategory, subject_key: str,
    fact_text: str, confidence: float, source_ref: str, min_confidence: float,
) -> tuple[MemoryFact | None, dict[str, Any] | None]:
    text = (fact_text or "").strip()
    if not text:
        return None, {"subject_key": subject_key, "reason": "empty_fact_text"}
    if confidence < min_confidence:
        return None, {"subject_key": subject_key, "reason": f"below_min_confidence:{confidence:.2f}<{min_confidence:.2f}"}
    sensitive = detect_sensitive_data(text)
    if sensitive:
        return None, {"subject_key": subject_key, "reason": f"sensitive_data_blocked:{','.join(sensitive)}"}
    fact = MemoryFact(
        tenant_id=tenant_id, category=category, subject_key=normalize_subject_key(subject_key),
        fact_text=text[:2000], confidence=round(min(1.0, max(0.0, float(confidence))), 4),
        source_ref=(source_ref or "agent_run")[:256],
    )
    return fact, None


def extract_facts_from_event(
    event: dict[str, Any],
    *,
    tenant_id: str = "default",
    min_confidence: float = 0.65,
) -> tuple[list[MemoryFact], list[dict[str, Any]]]:
    """Extract validated MemoryFact records from an agent_run or HITL decision event."""
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else event
    eff_tenant = str(event.get("tenant_id") or payload.get("tenant_id") or tenant_id).strip() or "default"
    event_type = str(event.get("event_type") or payload.get("event_type") or "").lower()
    source_ref = str(event.get("event_id") or payload.get("run_id") or payload.get("action_id") or event_type or "agent_run")

    accepted: list[MemoryFact] = []
    rejected: list[dict[str, Any]] = []

    raw_facts = payload.get("facts")
    if isinstance(raw_facts, list):
        for item in raw_facts:
            if not isinstance(item, dict):
                continue
            fact, rej = _validate_candidate(
                tenant_id=eff_tenant,
                category=_coerce_category(item.get("category"), "semantic"),
                subject_key=str(item.get("subject_key") or item.get("subject") or "general"),
                fact_text=str(item.get("fact_text") or item.get("text") or ""),
                confidence=float(item.get("confidence", 0.8)),
                source_ref=str(item.get("source_ref") or source_ref),
                min_confidence=min_confidence,
            )
            if fact is not None:
                accepted.append(fact)
            elif rej is not None:
                rejected.append(rej)
        return accepted, rejected

    if "hitl" in event_type or "decision" in payload:
        decision = str(payload.get("decision") or payload.get("status") or "").strip().lower()
        action_type = str(payload.get("action_type") or payload.get("tool_name") or "action").strip()
        if decision:
            default_text = str(payload.get("fact_text") or f"HITL policy for {action_type}: decision={decision}")
            fact, rej = _validate_candidate(
                tenant_id=eff_tenant,
                category=_coerce_category(payload.get("category"), "preference"),
                subject_key=str(payload.get("subject_key") or f"hitl_pref:{action_type}"),
                fact_text=default_text,
                confidence=float(payload.get("confidence", 0.85)),
                source_ref=source_ref,
                min_confidence=min_confidence,
            )
            if fact is not None:
                accepted.append(fact)
            elif rej is not None:
                rejected.append(rej)
        return accepted, rejected

    summary = str(payload.get("fact_text") or payload.get("summary") or payload.get("output") or "").strip()
    if summary:
        fact, rej = _validate_candidate(
            tenant_id=eff_tenant,
            category=_coerce_category(payload.get("category"), "episodic"),
            subject_key=str(payload.get("subject_key") or payload.get("agent_name") or "agent_run"),
            fact_text=summary,
            confidence=float(payload.get("confidence", 0.78)),
            source_ref=source_ref,
            min_confidence=min_confidence,
        )
        if fact is not None:
            accepted.append(fact)
        elif rej is not None:
            rejected.append(rej)
    return accepted, rejected


def extract_facts_from_batch(
    batch: MemoryConsolidationBatch,
    *,
    min_confidence: float | None = None,
) -> tuple[list[MemoryFact], list[dict[str, Any]]]:
    """Distill and validate all facts across a consolidation batch."""
    threshold = max(0.0, min(1.0, float(batch.min_confidence if min_confidence is None else min_confidence)))
    accepted: list[MemoryFact] = []
    rejected: list[dict[str, Any]] = []
    for event in batch.events:
        if not isinstance(event, dict):
            continue
        ev_facts, ev_rej = extract_facts_from_event(event, tenant_id=batch.tenant_id, min_confidence=threshold)
        accepted.extend(ev_facts)
        rejected.extend(ev_rej)
    return accepted, rejected

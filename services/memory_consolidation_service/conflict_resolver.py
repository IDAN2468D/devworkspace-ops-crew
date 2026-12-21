"""Conflict detection (superseded_by) and exponential memory decay scoring."""

from __future__ import annotations

from datetime import UTC, datetime

from shared.schemas_phase21 import MemoryConflictResolution, MemoryFact


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def compute_decay_score(
    created_at: datetime,
    *,
    half_life_days: float = 30.0,
    now: datetime | None = None,
) -> float:
    """Compute exponential half-life decay score in [0.0, 1.0]."""
    ref_now = _ensure_utc(now or datetime.now(UTC))
    origin = _ensure_utc(created_at)
    age_days = max(0.0, (ref_now - origin).total_seconds() / 86400.0)
    safe_half_life = max(0.01, float(half_life_days))
    score = 0.5 ** (age_days / safe_half_life)
    return round(min(1.0, max(0.0, score)), 6)


def resolve_conflicts(
    candidate: MemoryFact,
    existing_facts: list[MemoryFact],
) -> tuple[MemoryFact, list[MemoryConflictResolution]]:
    """Resolve conflicts on (tenant_id, category, subject_key) via superseded_by markers."""
    resolutions: list[MemoryConflictResolution] = []
    cand_norm = candidate.fact_text.strip().lower()
    cand_ts = _ensure_utc(candidate.created_at)

    matching = [
        f for f in existing_facts
        if f.id != candidate.id
        and f.superseded_by is None
        and f.tenant_id == candidate.tenant_id
        and f.category == candidate.category
        and f.subject_key == candidate.subject_key
    ]
    for old in matching:
        if old.fact_text.strip().lower() == cand_norm:
            old.confidence = max(old.confidence, candidate.confidence)
            old.updated_at = datetime.now(UTC)
            candidate.superseded_by = old.id
            continue
        old_ts = _ensure_utc(old.created_at)
        if old_ts > cand_ts and old.confidence >= candidate.confidence:
            candidate.superseded_by = old.id
            resolutions.append(
                MemoryConflictResolution(
                    tenant_id=candidate.tenant_id,
                    category=candidate.category,
                    subject_key=candidate.subject_key,
                    winner_fact_id=old.id,
                    superseded_fact_id=candidate.id,
                    reason="existing_newer_higher_confidence",
                )
            )
            break
        old.superseded_by = candidate.id
        old.updated_at = datetime.now(UTC)
        resolutions.append(
            MemoryConflictResolution(
                tenant_id=candidate.tenant_id,
                category=candidate.category,
                subject_key=candidate.subject_key,
                winner_fact_id=candidate.id,
                superseded_fact_id=old.id,
                reason="newer_fact_supersedes",
            )
        )
    return candidate, resolutions

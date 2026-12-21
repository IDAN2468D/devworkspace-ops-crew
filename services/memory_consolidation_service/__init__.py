"""Phase 21 — Async Episodic/Semantic Memory Consolidation microservice (:8012)."""

from services.memory_consolidation_service.config import (
    MemoryConsolidationSettings,
    get_memory_settings,
)
from services.memory_consolidation_service.conflict_resolver import (
    compute_decay_score,
    resolve_conflicts,
)
from services.memory_consolidation_service.extractor import (
    detect_sensitive_data,
    extract_facts_from_batch,
    extract_facts_from_event,
    normalize_subject_key,
)
from services.memory_consolidation_service.store import (
    ChromaSyncAdapter,
    InMemoryMemoryStore,
    MemoryConsolidationService,
    PostgresMemoryStore,
)

__all__ = [
    "ChromaSyncAdapter",
    "InMemoryMemoryStore",
    "MemoryConsolidationService",
    "MemoryConsolidationSettings",
    "PostgresMemoryStore",
    "compute_decay_score",
    "detect_sensitive_data",
    "extract_facts_from_batch",
    "extract_facts_from_event",
    "get_memory_settings",
    "normalize_subject_key",
    "resolve_conflicts",
]

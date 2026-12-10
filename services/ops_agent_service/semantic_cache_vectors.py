"""Deterministic text vectorization and similarity helpers for SemanticCache."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from shared.schemas import CacheMetadata

_TOKEN_RE = re.compile(r"[\w\u0590-\u05ff]+", re.UNICODE)
TOPIC_RAG_DOCUMENTS_UPDATED = "rag.documents.updated"


def _normalize_text(text: str) -> str:
    return " ".join(_TOKEN_RE.findall(text.lower()))


def _vectorize(text: str) -> dict[str, float]:
    """Deterministic lightweight vector combining word tokens and character 3-grams."""
    norm = _normalize_text(text)
    if not norm:
        return {}
    features: Counter[str] = Counter()
    for word in norm.split():
        features[f"w:{word}"] += 2.0
    compact = norm.replace(" ", "_")
    for i in range(max(0, len(compact) - 2)):
        features[f"g:{compact[i : i + 3]}"] += 1.0
    norm_val = math.sqrt(sum(v * v for v in features.values()))
    return {k: v / norm_val for k, v in features.items()} if norm_val else {}


def cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    dot = sum(val * vec_b.get(k, 0.0) for k, val in vec_a.items())
    return max(0.0, min(1.0, dot))


@dataclass
class CacheLookupResult:
    hit: bool
    value: str | None
    metadata: CacheMetadata

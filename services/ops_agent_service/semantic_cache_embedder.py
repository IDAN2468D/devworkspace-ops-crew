"""Phase 10.2 Dense Embeddings & Tenant-Isolated Helpers for Semantic Cache v2."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

import httpx

logger = logging.getLogger(__name__)
EmbedderMode = Literal["gemini", "local", "fallback"]
VectorType = list[float] | dict[str, float]
_TOKEN_RE = re.compile(r"[\w\u0590-\u05ff]+", re.UNICODE)
_VALID_MODES: frozenset[str] = frozenset({"gemini", "local", "fallback"})


def normalize_text(text: str) -> str:
    return " ".join(_TOKEN_RE.findall((text or "").lower()))


def normalize_tenant_id(tenant_id: str | None) -> str:
    return (tenant_id or "").strip().lower() or "default"


def build_tenant_namespace(tenant_id: str, namespace: str = "default") -> str:
    ns = (namespace or "default").strip().lower() or "default"
    return f"tenant:{normalize_tenant_id(tenant_id)}:{ns}"


def build_tenant_cache_key(tenant_id: str, prompt: str, namespace: str = "default") -> str:
    tid = normalize_tenant_id(tenant_id)
    ns = (namespace or "default").strip().lower() or "default"
    digest = hashlib.sha256(f"{tid}|{ns}|{normalize_text(prompt)}".encode()).hexdigest()[:16]
    return f"ops:semcache:{tid}:{ns}:{digest}"


def vectorize_3gram(text: str) -> dict[str, float]:
    """Deterministic L2-normalized sparse vector combining word tokens and character 3-grams."""
    norm = normalize_text(text)
    if not norm:
        return {}
    features: Counter[str] = Counter()
    for word in norm.split():
        features[f"w:{word}"] += 2.0
    compact = norm.replace(" ", "_")
    for idx in range(max(0, len(compact) - 2)):
        features[f"g:{compact[idx : idx + 3]}"] += 1.0
    mag = math.sqrt(sum(v * v for v in features.values()))
    return {k: v / mag for k, v in features.items()} if mag else {}


def vectorize_local_dense(text: str, *, dim: int = 128) -> list[float]:
    """Deterministic hashed dense embedding projection (L2-normalized) with zero ML deps."""
    sparse = vectorize_3gram(text)
    if not sparse:
        return [0.0] * dim
    vec = [0.0] * dim
    for feat, weight in sparse.items():
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        vec[int.from_bytes(digest[:4], "big") % dim] += (1.0 if (digest[4] & 1) == 0 else -1.0) * weight
    mag = math.sqrt(sum(v * v for v in vec))
    return [v / mag for v in vec] if mag else vec


def cosine_similarity(vec_a: VectorType, vec_b: VectorType) -> float:
    """Compute clamped cosine similarity for dense float vectors or sparse dict vectors."""
    if not vec_a or not vec_b:
        return 0.0
    if isinstance(vec_a, Mapping) and isinstance(vec_b, Mapping):
        if len(vec_a) > len(vec_b):
            vec_a, vec_b = vec_b, vec_a
        dot = sum(float(v) * float(vec_b.get(k, 0.0)) for k, v in vec_a.items())
        return max(0.0, min(1.0, dot))
    if isinstance(vec_a, Sequence) and isinstance(vec_b, Sequence) and len(vec_a) == len(vec_b):
        dot = sum(float(a) * float(b) for a, b in zip(vec_a, vec_b, strict=True))
        mag = math.sqrt(sum(float(a) ** 2 for a in vec_a)) * math.sqrt(sum(float(b) ** 2 for b in vec_b))
        return max(0.0, min(1.0, dot / mag)) if mag else 0.0
    return 0.0


def rank_top_k(
    query_vec: VectorType,
    entries: Sequence[tuple[str, dict[str, Any]]],
    *,
    tenant_id: str,
    threshold: float = 0.85,
    top_k: int = 5,
) -> list[tuple[str, float, dict[str, Any]]]:
    """Return top-K matching entries strictly filtered to `tenant_id` above `threshold`."""
    expected = normalize_tenant_id(tenant_id)
    matches: list[tuple[str, float, dict[str, Any]]] = []
    for key, entry in entries:
        if normalize_tenant_id(str(entry.get("tenant_id", ""))) != expected or not entry.get("vector"):
            continue
        sim = cosine_similarity(query_vec, entry["vector"])
        if sim >= threshold:
            matches.append((key, round(sim, 4), entry))
    matches.sort(key=lambda item: item[1], reverse=True)
    return matches[: max(1, int(top_k))]


class SemanticCacheEmbedder:
    """Multi-backend embedder supporting `gemini`, `local` dense, and `fallback` 3-gram modes."""

    def __init__(
        self,
        mode: str | None = None,
        *,
        api_key: str | None = None,
        gemini_model: str = "gemini-embedding-001",
        local_dim: int = 128,
        timeout_seconds: float = 5.0,
        gemini_embed_fn: Callable[[str], list[float]] | None = None,
    ) -> None:
        raw_mode = (mode or os.getenv("SEMANTIC_CACHE_EMBEDDER", "fallback")).strip().lower()
        self.mode: EmbedderMode = raw_mode if raw_mode in _VALID_MODES else "fallback"  # type: ignore[assignment]
        self.api_key = api_key if api_key is not None else (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "")
        self.gemini_model = gemini_model
        self.local_dim = max(16, int(local_dim))
        self.timeout_seconds = max(0.5, float(timeout_seconds))
        self._gemini_embed_fn = gemini_embed_fn

    def _embed_gemini(self, text: str) -> list[float]:
        if self._gemini_embed_fn is not None:
            return [float(x) for x in self._gemini_embed_fn(text)]
        if not self.api_key:
            raise ValueError("Missing GEMINI_API_KEY/GOOGLE_API_KEY")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:embedContent?key={self.api_key}"
        resp = httpx.post(url, json={"content": {"parts": [{"text": text}]}}, timeout=self.timeout_seconds)
        resp.raise_for_status()
        values = resp.json().get("embedding", {}).get("values", [])
        if not values:
            raise ValueError("Empty embedding vector returned by Gemini API")
        return [float(x) for x in values]

    def embed(self, text: str) -> VectorType:
        """Embed text using configured backend with automatic deterministic 3-gram fallback."""
        if self.mode == "gemini":
            try:
                return self._embed_gemini(text)
            except Exception as exc:
                logger.warning("Gemini embedder failed (%s); falling back to 3-gram vector", exc)
                return vectorize_3gram(text)
        return vectorize_local_dense(text, dim=self.local_dim) if self.mode == "local" else vectorize_3gram(text)

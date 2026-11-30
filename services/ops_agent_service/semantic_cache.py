import hashlib
import json
import logging
import math
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from shared.observability import InMemoryMetricsRegistry
from shared.schemas import CacheMetadata

logger = logging.getLogger(__name__)
_TOKEN_RE = re.compile(r"[\w\u0590-\u05ff]+", re.UNICODE)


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


class SemanticCache:
    """Redis-backed semantic cache with deterministic in-memory fallback and Prometheus counters."""

    def __init__(
        self,
        *,
        redis_url: str = "redis://redis:6379/0",
        enabled: bool = False,
        ttl_seconds: int = 300,
        similarity_threshold: float = 0.85,
        service_name: str = "ops-agent-service",
        registry: InMemoryMetricsRegistry | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.redis_url = redis_url
        self.enabled = enabled
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.similarity_threshold = float(similarity_threshold)
        self.service_name = service_name
        self.registry = registry
        self._clock = clock
        self._redis: Any = None
        self._memory: dict[str, dict[str, dict[str, Any]]] = {}
        if self.enabled:
            self._connect_redis()

    def _connect_redis(self) -> None:
        try:
            import redis

            client = redis.Redis.from_url(self.redis_url, decode_responses=True)
            client.ping()
            self._redis = client
        except Exception as exc:
            logger.warning("SemanticCache Redis unavailable (%s); using in-memory fallback", exc)
            self._redis = None

    @property
    def backend(self) -> str:
        return "redis" if self._redis is not None else "memory"

    @staticmethod
    def _prompt_key(prompt: str) -> str:
        return hashlib.sha256(_normalize_text(prompt).encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _redis_key(namespace: str, key: str) -> str:
        return f"ops:semcache:{namespace}:{key}"

    def _record_metric(self, hit: bool) -> None:
        if self.registry is None:
            return
        name = "semantic_cache_hits_total" if hit else "semantic_cache_misses_total"
        desc = "Total semantic cache hits." if hit else "Total semantic cache misses."
        self.registry.inc_counter(name, desc, {"service": self.service_name, "backend": self.backend}, 1.0)

    def _iter_entries(self, namespace: str) -> list[tuple[str, dict[str, Any]]]:
        now = self._clock()
        if self._redis is not None:
            try:
                prefix = f"ops:semcache:{namespace}:"
                results: list[tuple[str, dict[str, Any]]] = []
                for rkey in self._redis.scan_iter(match=f"{prefix}*"):
                    raw = self._redis.get(rkey)
                    if raw:
                        results.append((rkey.removeprefix(prefix), json.loads(raw)))
                return results
            except Exception as exc:
                logger.warning("SemanticCache Redis read failed (%s); falling back to memory", exc)
                self._redis = None

        bucket = self._memory.get(namespace, {})
        for k in [k for k, entry in bucket.items() if float(entry.get("expires_at", 0.0)) <= now]:
            bucket.pop(k, None)
        return list(bucket.items())

    def get(self, prompt: str, namespace: str = "default") -> CacheLookupResult:
        query_vec = _vectorize(prompt)
        best_sim, best_key, best_val, best_ttl = 0.0, None, None, 0
        for key, entry in self._iter_entries(namespace):
            sim = cosine_similarity(query_vec, entry.get("vector", {}))
            if sim >= self.similarity_threshold and sim > best_sim:
                best_sim = sim
                best_key = key
                best_val = str(entry.get("value", ""))
                best_ttl = int(entry.get("ttl_seconds", self.ttl_seconds))

        if best_val is not None:
            self._record_metric(hit=True)
            meta = CacheMetadata(
                cache_hit=True,
                similarity=round(best_sim, 4),
                ttl_seconds=best_ttl,
                backend=self.backend,
                cache_key=best_key,
            )
            return CacheLookupResult(hit=True, value=best_val, metadata=meta)

        self._record_metric(hit=False)
        meta = CacheMetadata(cache_hit=False, ttl_seconds=self.ttl_seconds, backend=self.backend)
        return CacheLookupResult(hit=False, value=None, metadata=meta)

    def set(
        self,
        prompt: str,
        value: str,
        namespace: str = "default",
        ttl_seconds: int | None = None,
    ) -> CacheMetadata:
        ttl = max(1, int(ttl_seconds if ttl_seconds is not None else self.ttl_seconds))
        key = self._prompt_key(prompt)
        entry = {
            "prompt": prompt,
            "value": value,
            "vector": _vectorize(prompt),
            "ttl_seconds": ttl,
            "expires_at": self._clock() + ttl,
        }
        if self._redis is not None:
            try:
                self._redis.setex(self._redis_key(namespace, key), ttl, json.dumps(entry, ensure_ascii=False))
                return CacheMetadata(cache_hit=False, similarity=1.0, ttl_seconds=ttl, backend="redis", cache_key=key)
            except Exception as exc:
                logger.warning("SemanticCache Redis write failed (%s); falling back to memory", exc)
                self._redis = None

        self._memory.setdefault(namespace, {})[key] = entry
        return CacheMetadata(cache_hit=False, similarity=1.0, ttl_seconds=ttl, backend="memory", cache_key=key)

    def clear(self, namespace: str | None = None) -> None:
        if namespace is None:
            self._memory.clear()
        else:
            self._memory.pop(namespace, None)

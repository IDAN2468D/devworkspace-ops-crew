import hashlib
import json
import logging
import time
from collections.abc import Callable
from typing import Any

from services.ops_agent_service.semantic_cache_embedder import (
    SemanticCacheEmbedder,
    build_tenant_namespace,
    cosine_similarity,
    normalize_tenant_id,
    normalize_text,
)
from services.ops_agent_service.semantic_cache_vectors import (  # noqa: F401
    TOPIC_RAG_DOCUMENTS_UPDATED,
    CacheLookupResult,
    _normalize_text,
    _vectorize,
)
from shared.observability import InMemoryMetricsRegistry
from shared.schemas import CacheMetadata

logger = logging.getLogger(__name__)


class SemanticCache:
    """Redis-backed semantic cache with dense/3-gram embedder, strict tenant isolation & memory fallback."""

    def __init__(
        self, *, redis_url: str = "redis://redis:6379/0", enabled: bool = False,
        ttl_seconds: int = 300, similarity_threshold: float = 0.85,
        service_name: str = "ops-agent-service", registry: InMemoryMetricsRegistry | None = None,
        clock: Callable[[], float] = time.monotonic,
        embedder: SemanticCacheEmbedder | None = None, embedder_mode: str | None = None,
    ) -> None:
        self.redis_url, self.enabled = redis_url, enabled
        self.ttl_seconds, self.similarity_threshold = max(1, int(ttl_seconds)), float(similarity_threshold)
        self.service_name, self.registry, self._clock = service_name, registry, clock
        self.embedder = embedder or SemanticCacheEmbedder(mode=embedder_mode)
        self._redis: Any = None
        self._memory: dict[str, dict[str, dict[str, Any]]] = {}
        self._doc_deps: dict[str, set[tuple[str, str]]] = {}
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
    def _prompt_key(prompt: str, tenant_id: str = "default") -> str:
        return hashlib.sha256(f"{normalize_tenant_id(tenant_id)}|{normalize_text(prompt)}".encode()).hexdigest()[:16]

    @staticmethod
    def _redis_key(scoped_ns: str, key: str) -> str:
        return f"ops:semcache:{scoped_ns}:{key}"

    @staticmethod
    def _doc_deps_key(doc_id: str) -> str:
        return f"cache:doc_deps:{doc_id}"

    def _record_metric(self, hit: bool) -> None:
        if self.registry is not None:
            name = "semantic_cache_hits_total" if hit else "semantic_cache_misses_total"
            desc = "Total semantic cache hits." if hit else "Total semantic cache misses."
            self.registry.inc_counter(name, desc, {"service": self.service_name, "backend": self.backend}, 1.0)

    def _record_invalidation(self, count: int, reason: str = "doc_updated") -> None:
        if self.registry is not None and count > 0:
            self.registry.inc_counter(
                "semantic_cache_invalidations_total", "Total semantic cache entries invalidated.",
                {"service": self.service_name, "backend": self.backend, "reason": reason}, float(count),
            )

    def _iter_entries(self, scoped_ns: str) -> list[tuple[str, dict[str, Any]]]:
        now = self._clock()
        if self._redis is not None:
            try:
                prefix = f"ops:semcache:{scoped_ns}:"
                return [(rk.removeprefix(prefix), json.loads(raw)) for rk in self._redis.scan_iter(match=f"{prefix}*") if (raw := self._redis.get(rk))]
            except Exception as exc:
                logger.warning("SemanticCache Redis read failed (%s); falling back to memory", exc)
                self._redis = None
        bucket = self._memory.get(scoped_ns, {})
        for k in [k for k, entry in bucket.items() if float(entry.get("expires_at", 0.0)) <= now]:
            bucket.pop(k, None)
        return list(bucket.items())

    def get(self, prompt: str, namespace: str = "default", *, tenant_id: str = "default") -> CacheLookupResult:
        tid, scoped_ns = normalize_tenant_id(tenant_id), build_tenant_namespace(tenant_id, namespace)
        query_vec = self.embedder.embed(prompt)
        best_sim, best_key, best_val, best_ttl = 0.0, None, None, 0
        for key, entry in self._iter_entries(scoped_ns):
            if normalize_tenant_id(str(entry.get("tenant_id", ""))) != tid:
                continue
            sim = cosine_similarity(query_vec, entry.get("vector", {}))
            if sim >= self.similarity_threshold and sim > best_sim:
                best_sim, best_key, best_val = sim, key, str(entry.get("value", ""))
                best_ttl = int(entry.get("ttl_seconds", self.ttl_seconds))
        if best_val is not None:
            self._record_metric(hit=True)
            meta = CacheMetadata(cache_hit=True, similarity=round(best_sim, 4), ttl_seconds=best_ttl, backend=self.backend, cache_key=best_key)
            return CacheLookupResult(hit=True, value=best_val, metadata=meta)
        self._record_metric(hit=False)
        return CacheLookupResult(hit=False, value=None, metadata=CacheMetadata(cache_hit=False, ttl_seconds=self.ttl_seconds, backend=self.backend))

    def set(
        self, prompt: str, value: str, namespace: str = "default", ttl_seconds: int | None = None,
        source_ids: list[str] | None = None, doc_hashes: dict[str, str] | None = None, *, tenant_id: str = "default",
    ) -> CacheMetadata:
        tid, scoped_ns = normalize_tenant_id(tenant_id), build_tenant_namespace(tenant_id, namespace)
        ttl = max(1, int(ttl_seconds if ttl_seconds is not None else self.ttl_seconds))
        key = self._prompt_key(prompt, tenant_id=tid)
        sources = list(dict.fromkeys([*(source_ids or []), *(doc_hashes or {}).keys()]))
        entry = {
            "tenant_id": tid, "prompt": prompt, "value": value, "vector": self.embedder.embed(prompt),
            "ttl_seconds": ttl, "expires_at": self._clock() + ttl, "source_ids": sources, "doc_hashes": dict(doc_hashes or {}),
        }
        rkey = self._redis_key(scoped_ns, key)
        if self._redis is not None:
            try:
                pipe = self._redis.pipeline()
                pipe.setex(rkey, ttl, json.dumps(entry, ensure_ascii=False))
                for doc_id in sources:
                    dep_key = self._doc_deps_key(doc_id)
                    pipe.sadd(dep_key, rkey)
                    pipe.expire(dep_key, ttl)
                pipe.execute()
                return CacheMetadata(cache_hit=False, similarity=1.0, ttl_seconds=ttl, backend="redis", cache_key=key)
            except Exception as exc:
                logger.warning("SemanticCache Redis write failed (%s); falling back to memory", exc)
                self._redis = None
        self._memory.setdefault(scoped_ns, {})[key] = entry
        for doc_id in sources:
            self._doc_deps.setdefault(doc_id, set()).add((scoped_ns, key))
        return CacheMetadata(cache_hit=False, similarity=1.0, ttl_seconds=ttl, backend="memory", cache_key=key)

    def invalidate_by_doc(self, doc_id: str, reason: str = "doc_updated") -> int:
        if not doc_id:
            return 0
        if self._redis is not None:
            dep_key = self._doc_deps_key(doc_id)
            try:
                cache_keys = list(self._redis.smembers(dep_key) or [])
                pipe = self._redis.pipeline()
                for ck in cache_keys:
                    pipe.delete(ck)
                pipe.delete(dep_key)
                pipe.execute()
                self._record_invalidation(len(cache_keys), reason=reason)
                return len(cache_keys)
            except Exception as exc:
                logger.warning("SemanticCache Redis invalidation failed (%s); falling back to memory", exc)
                self._redis = None
        deps = self._doc_deps.pop(doc_id, set())
        removed = sum(1 for ns, k in deps if self._memory.get(ns, {}).pop(k, None) is not None)
        self._record_invalidation(removed, reason=reason)
        return removed

    async def handle_document_updated_event(self, topic: str, event: Any) -> int:
        if topic != TOPIC_RAG_DOCUMENTS_UPDATED:
            return 0
        payload = event.payload if hasattr(event, "payload") else (event if isinstance(event, dict) else {})
        doc_id = str(payload.get("doc_id") or "").strip()
        return self.invalidate_by_doc(doc_id=doc_id, reason="doc_updated") if doc_id else 0

    async def start_invalidation_consumer(self, event_bus: Any, group_id: str = "ops-agent-cache-invalidator") -> None:
        async def _on_event(topic: str, event: Any) -> None:
            await self.handle_document_updated_event(topic, event)

        await event_bus.start_consumer(topics=[TOPIC_RAG_DOCUMENTS_UPDATED], group_id=group_id, handler=_on_event)

    def clear(self, namespace: str | None = None, *, tenant_id: str | None = None) -> None:
        if namespace is None and tenant_id is None:
            self._memory.clear()
            self._doc_deps.clear()
            return
        targets = (
            {build_tenant_namespace(tenant_id or "default", namespace)}
            if namespace is not None
            else {ns for ns in self._memory if ns.startswith(f"tenant:{normalize_tenant_id(tenant_id)}:")}
        )
        for ns in targets:
            self._memory.pop(ns, None)
        for doc_id in list(self._doc_deps):
            self._doc_deps[doc_id] = {(ns, k) for ns, k in self._doc_deps[doc_id] if ns not in targets}
            if not self._doc_deps[doc_id]:
                self._doc_deps.pop(doc_id, None)

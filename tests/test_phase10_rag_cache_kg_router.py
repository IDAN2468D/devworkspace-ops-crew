"""Phase 10.2 unit tests: Bilingual RAG, Dense Semantic Cache Embedder, KG Store + BFS, ModelRouter Optimizer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from services.ops_agent_service.kg_store import InMemoryKGStore, PostgresKGStore, create_kg_store
from services.ops_agent_service.model_router_cache import (
    ModelRouterOptimizer,
    TenantBudgetExceededError,
)
from services.ops_agent_service.semantic_cache_embedder import (
    SemanticCacheEmbedder,
    build_tenant_cache_key,
    build_tenant_namespace,
    cosine_similarity,
    rank_top_k,
)
from services.search_service.bilingual_terms import (
    expand_bilingual_query,
    extract_bilingual_expansions,
)

# ---------------------------------------------------------------------------
# 1. Bilingual Hebrew <-> English Query Expansion
# ---------------------------------------------------------------------------


def test_bilingual_hebrew_to_english_expansion() -> None:
    expanded = expand_bilingual_query("שגיאה בפריסה של בסיס נתונים בקוברנטיס")
    lowered = expanded.lower()
    assert "error" in lowered
    assert "deployment" in lowered
    assert "database" in lowered
    assert "kubernetes" in lowered


def test_bilingual_english_to_hebrew_expansion() -> None:
    expanded = expand_bilingual_query("high latency incident in cache service")
    assert "זמן" in expanded and "תגובה" in expanded
    assert "תקלה" in expanded
    assert "מטמון" in expanded
    assert "שירות" in expanded


def test_bilingual_no_duplicate_tokens_when_both_languages_present() -> None:
    expanded = expand_bilingual_query("deployment פריסה error שגיאה")
    tokens = expanded.lower().split()
    assert len(tokens) == len(set(tokens))
    assert extract_bilingual_expansions("deployment פריסה error שגיאה") == []


def test_bilingual_multiword_phrase_and_empty_query() -> None:
    assert expand_bilingual_query("   ") == ""
    assert extract_bilingual_expansions("") == []
    expanded = expand_bilingual_query("בדיקת רדיוס פגיעה וגרף ידע")
    assert "blast" in expanded and "radius" in expanded
    assert "knowledge" in expanded and "graph" in expanded


# ---------------------------------------------------------------------------
# 2. Dense Semantic Cache Embedder + Fallback + Tenant Isolation
# ---------------------------------------------------------------------------


def test_embedder_fallback_3gram_deterministic() -> None:
    embedder = SemanticCacheEmbedder(mode="fallback")
    vec_a = embedder.embed("check kubernetes pod latency")
    vec_b = embedder.embed("check kubernetes pod latency")
    vec_c = embedder.embed("financial quarterly tax report")
    assert isinstance(vec_a, dict)
    assert cosine_similarity(vec_a, vec_b) == pytest.approx(1.0, abs=1e-4)
    assert cosine_similarity(vec_a, vec_c) < 0.35


def test_embedder_local_dense_vectors_and_similarity() -> None:
    embedder = SemanticCacheEmbedder(mode="local", local_dim=64)
    vec_a = embedder.embed("ops-agent-service error in deployment")
    vec_b = embedder.embed("ops-agent-service error in deployment logs")
    vec_c = embedder.embed("banana smoothie recipe")
    assert isinstance(vec_a, list) and len(vec_a) == 64
    assert cosine_similarity(vec_a, vec_b) > 0.7
    assert cosine_similarity(vec_a, vec_c) < 0.35


def test_embedder_gemini_injected_and_graceful_fallback() -> None:
    embedder = SemanticCacheEmbedder(mode="gemini", gemini_embed_fn=lambda t: [1.0, 0.0] if "k8s" in t else [0.0, 1.0])
    v1 = embedder.embed("k8s pod crash")
    v2 = embedder.embed("k8s node restart")
    v3 = embedder.embed("billing invoice")
    assert v1 == [1.0, 0.0]
    assert cosine_similarity(v1, v2) == pytest.approx(1.0)
    assert cosine_similarity(v1, v3) == pytest.approx(0.0)

    # Without API key, gemini mode gracefully falls back to deterministic 3-gram dict
    failing = SemanticCacheEmbedder(mode="gemini", api_key="")
    fallback_vec = failing.embed("check service health")
    assert isinstance(fallback_vec, dict) and len(fallback_vec) > 0


def test_embedder_strict_tenant_isolation() -> None:
    embedder = SemanticCacheEmbedder(mode="local", local_dim=64)
    prompt = "show active alerts for ops-agent-service"
    q_vec = embedder.embed(prompt)

    assert build_tenant_namespace("tenant-a", "ops") != build_tenant_namespace("tenant-b", "ops")
    assert build_tenant_cache_key("tenant-a", prompt) != build_tenant_cache_key("tenant-b", prompt)

    entries = [
        ("k_a", {"tenant_id": "tenant-a", "vector": q_vec, "value": "secret-a"}),
        ("k_b", {"tenant_id": "tenant-b", "vector": q_vec, "value": "secret-b"}),
    ]
    hits_a = rank_top_k(q_vec, entries, tenant_id="tenant-a", threshold=0.85)
    hits_b = rank_top_k(q_vec, entries, tenant_id="tenant-b", threshold=0.85)
    assert len(hits_a) == 1 and hits_a[0][2]["value"] == "secret-a"
    assert len(hits_b) == 1 and hits_b[0][2]["value"] == "secret-b"
    assert rank_top_k(q_vec, entries, tenant_id="tenant-c", threshold=0.85) == []


# ---------------------------------------------------------------------------
# 3. Persistent Bi-Temporal KG Store + Multi-Hop BFS + Cycle Protection
# ---------------------------------------------------------------------------


def test_kg_store_bitemporal_and_multihop_bfs_blast_radius() -> None:
    store = InMemoryKGStore()
    t0 = datetime(2026, 6, 1, tzinfo=UTC)
    t1 = t0 + timedelta(hours=1)
    t2 = t0 + timedelta(hours=2)

    # 4-hop chain: db -> api -> gateway -> frontend -> cdn
    store.add_edge("tenant-1", "service:db", "impacts", "service:api", valid_from=t0)
    store.add_edge("tenant-1", "service:api", "impacts", "service:gateway", valid_from=t0)
    store.add_edge("tenant-1", "service:gateway", "impacts", "service:frontend", valid_from=t0)
    store.add_edge("tenant-1", "service:frontend", "impacts", "service:cdn", valid_from=t0)

    blast = store.traverse_blast_radius("tenant-1", "service:db", max_depth=3, as_of=t1)
    assert blast.depths == {"service:api": 1, "service:gateway": 2, "service:frontend": 3}
    assert "service:cdn" not in blast.affected_entities
    assert blast.total_impacted == 3

    # Expire hop 2 at t1 -> at t2 only hop 1 remains impacted
    assert store.expire_edge("tenant-1", "service:api", "impacts", "service:gateway", valid_to=t1)
    blast_after = store.traverse_blast_radius("tenant-1", "service:db", max_depth=3, as_of=t2)
    assert blast_after.depths == {"service:api": 1}


def test_kg_store_cycle_protection_and_tenant_isolation() -> None:
    store = InMemoryKGStore()
    t0 = datetime(2026, 6, 1, tzinfo=UTC)

    # Cyclic graph for tenant-a: A -> B -> C -> A
    store.add_edge("tenant-a", "svc:a", "calls", "svc:b", valid_from=t0)
    store.add_edge("tenant-a", "svc:b", "calls", "svc:c", valid_from=t0)
    store.add_edge("tenant-a", "svc:c", "calls", "svc:a", valid_from=t0)
    # Different tenant-b edge from same root name
    store.add_edge("tenant-b", "svc:a", "calls", "svc:secret-b", valid_from=t0)

    blast_a = store.traverse_blast_radius("tenant-a", "svc:a", max_depth=5, as_of=t0)
    assert blast_a.depths == {"svc:b": 1, "svc:c": 2}
    assert "svc:secret-b" not in blast_a.affected_entities

    blast_b = store.traverse_blast_radius("tenant-b", "svc:a", max_depth=5, as_of=t0)
    assert blast_b.depths == {"svc:secret-b": 1}


def test_postgres_kg_store_mocked_persistence_and_fallback() -> None:
    # 1. Invalid/unreachable DSN falls back cleanly to InMemoryKGStore
    fallback_store = create_kg_store(database_url="")
    assert fallback_store.backend == "memory"

    # 2. Mocked DB connection verifies SQL persistence against kg_edges with tenant_id
    rows_db: list[tuple[Any, ...]] = []

    class _FakeCursor:
        rowcount = 0

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_: Any) -> None:
            return None

        def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
            if sql.startswith("INSERT INTO kg_edges"):
                rows_db.append(params)
                self.rowcount = 1
            elif sql.startswith("SELECT source_entity"):
                tid, ts = params[0], params[1]
                self._selected = [
                    (r[2], r[3], r[4], r[5], r[6], r[7])
                    for r in rows_db
                    if r[1] == tid and r[5] <= ts and (r[6] is None or r[6] > ts)
                ]

        def fetchall(self) -> list[tuple[Any, ...]]:
            return getattr(self, "_selected", [])

    class _FakeConn:
        def __enter__(self) -> _FakeConn:
            return self

        def __exit__(self, *_: Any) -> None:
            return None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

        def commit(self) -> None:
            return None

    pg = PostgresKGStore(conn_factory=_FakeConn)
    assert pg.backend == "postgres"
    t0 = datetime(2026, 6, 1, tzinfo=UTC)
    pg.add_edge("acme", "svc:auth", "impacts", "svc:api", valid_from=t0, metadata={"src": "ci"})
    pg.add_edge("other", "svc:auth", "impacts", "svc:leak", valid_from=t0)

    blast = pg.traverse_blast_radius("acme", "svc:auth", max_depth=2, as_of=t0)
    assert blast.affected_entities == ["svc:api"]


# ---------------------------------------------------------------------------
# 4. ModelRouter Optimizer: Context Cache + EWMA Latency + Daily Budget
# ---------------------------------------------------------------------------


def test_model_router_context_cache_toggle_and_ttl() -> None:
    now = [100.0]
    prompt = "You are OpsSupervisor. " * 20

    disabled = ModelRouterOptimizer(context_cache_enabled=False, clock=lambda: now[0])
    assert disabled.get_or_create_context_cache("tenant-a", "gemini-2.5-flash", prompt) is None

    opt = ModelRouterOptimizer(context_cache_enabled=True, clock=lambda: now[0])
    first = opt.get_or_create_context_cache("tenant-a", "gemini-2.5-flash", prompt, ttl_seconds=60)
    second = opt.get_or_create_context_cache("tenant-a", "gemini-2.5-flash", prompt, ttl_seconds=60)
    other_tenant = opt.get_or_create_context_cache("tenant-b", "gemini-2.5-flash", prompt, ttl_seconds=60)

    assert first is not None and first.hit is False
    assert second is not None and second.hit is True and second.cache_id == first.cache_id
    assert second.estimated_saved_tokens > 0
    assert other_tenant is not None and other_tenant.hit is False and other_tenant.cache_id != first.cache_id

    # After TTL expires, entry misses and refreshes
    now[0] += 61.0
    expired = opt.get_or_create_context_cache("tenant-a", "gemini-2.5-flash", prompt, ttl_seconds=60)
    assert expired is not None and expired.hit is False


def test_model_router_ewma_latency_proactive_failover() -> None:
    opt = ModelRouterOptimizer(ewma_latency_ms_limit=8000, ewma_alpha=0.5)
    opt.record_latency("gemini-2.5-pro", 9500.0)
    opt.record_latency("gemini-2.5-flash", 1200.0)
    opt.record_latency("gemini-3.5-flash-lite", 600.0)

    assert opt.is_model_slow("gemini-2.5-pro") is True
    assert opt.is_model_slow("gemini-2.5-flash") is False

    ordered = opt.prioritize_models(["gemini-2.5-pro", "gemini-2.5-flash", "gemini-3.5-flash-lite"])
    assert ordered == ["gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-pro"]


def test_model_router_daily_tenant_budget_and_output_budget_integration() -> None:
    opt = ModelRouterOptimizer(daily_budget_usd=1.0, day_provider=lambda: "2026-12-10")
    opt.record_spend("tenant-a", 0.85)
    opt.record_spend("tenant-b", 0.10)

    check_a = opt.check_tenant_budget("tenant-a", estimated_cost_usd=0.10)
    check_b = opt.check_tenant_budget("tenant-b", estimated_cost_usd=0.10)
    assert check_a.allowed is True and check_a.recommended_output_chars == 2000
    assert check_b.allowed is True and check_b.recommended_output_chars == 4000

    # Output budget scales down cleanly for near-limit tenant-a
    long_text = "\n".join(f"line {i}: normal log message payload" for i in range(200))
    budgeted = opt.apply_budgeted_output("tenant-a", long_text)
    assert len(budgeted) <= 2000
    assert "OUTPUT_BUDGET_APPLIED" in budgeted

    # Exceeding daily budget raises TenantBudgetExceededError for tenant-a only
    with pytest.raises(TenantBudgetExceededError):
        opt.enforce_tenant_budget("tenant-a", estimated_cost_usd=0.25)
    assert opt.enforce_tenant_budget("tenant-b", estimated_cost_usd=0.25).allowed is True


# ---------------------------------------------------------------------------
# 5. Wave 2B Live Wiring Integration Tests
# ---------------------------------------------------------------------------


def test_query_rewriter_wires_bilingual_expansion() -> None:
    from services.search_service.query_rewriter import QueryRewriter

    rewriter = QueryRewriter()
    he_res = rewriter.rewrite("בבקשה תבדוק שגיאה בפריסה של בסיס נתונים")
    lowered = he_res.rewritten_query.lower()
    assert "error" in lowered and "deployment" in lowered and "database" in lowered
    assert any(t.lower() == "deployment" for t in he_res.expanded_terms)

    en_res = rewriter.rewrite("high latency incident in cache service", expand_english_to_hebrew=True)
    assert "תקלה" in en_res.rewritten_query and "מטמון" in en_res.rewritten_query
    # Pure English queries remain clean by default (backwards compatible with legacy search tests)
    assert rewriter.rewrite("Kafka architecture").rewritten_query == "Kafka architecture"


def test_reranker_modes_gemini_cross_encoder_and_lexical_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.search_service.reranker import PostRRFReranker

    candidates = [
        {"doc_id": "d1", "title": "Auth Spec", "snippet": "OAuth2 token flow", "rrf_score": 0.9},
        {"doc_id": "d2", "title": "Cache Spec", "snippet": "Redis semantic cache", "rrf_score": 0.8},
    ]

    # Gemini live scorer overrides ranking
    monkeypatch.setenv("RERANKER_MODE", "gemini")
    gemini_reranker = PostRRFReranker(llm_scorer=lambda _q, _c: {"d1": 0.25, "d2": 0.95})
    assert gemini_reranker.mode == "gemini"
    selected, citations = gemini_reranker.rerank("semantic cache", candidates)
    assert selected[0]["doc_id"] == "d2" and citations[0].score == pytest.approx(0.95)

    # Cross-Encoder scorer overrides ranking
    ce_reranker = PostRRFReranker(mode="cross_encoder", cross_encoder_scorer=lambda _q, _c: {"d1": 0.91, "d2": 0.12})
    sel_ce, _ = ce_reranker.rerank("semantic cache", candidates)
    assert sel_ce[0]["doc_id"] == "d1"

    # Missing API key / error cleanly falls back to deterministic lexical formula
    fallback_reranker = PostRRFReranker(mode="gemini", api_key="")
    sel_fb, cit_fb = fallback_reranker.rerank("Redis semantic cache", candidates)
    assert sel_fb[0]["doc_id"] == "d2" and cit_fb[0].score > 0.0


def test_semantic_cache_wires_embedder_and_strict_tenant_isolation() -> None:
    from services.ops_agent_service.semantic_cache import SemanticCache

    cache = SemanticCache(embedder_mode="local", similarity_threshold=0.75)
    assert cache.embedder.mode == "local"
    cache.set("check kubernetes pod latency", "tenant-a-answer", namespace="ops", tenant_id="tenant-a")
    cache.set("check kubernetes pod latency", "tenant-b-answer", namespace="ops", tenant_id="tenant-b")

    hit_a = cache.get("check kubernetes pod latency", namespace="ops", tenant_id="tenant-a")
    hit_b = cache.get("check kubernetes pod latency", namespace="ops", tenant_id="tenant-b")
    miss_c = cache.get("check kubernetes pod latency", namespace="ops", tenant_id="tenant-c")

    assert hit_a.hit is True and hit_a.value == "tenant-a-answer"
    assert hit_b.hit is True and hit_b.value == "tenant-b-answer"
    assert miss_c.hit is False


def test_knowledge_graph_wires_kg_store_and_traverse_blast_radius() -> None:
    from services.ops_agent_service.knowledge_graph import BiTemporalKnowledgeGraph

    kg = BiTemporalKnowledgeGraph(database_url="")
    assert kg.backend == "memory"
    t0 = datetime(2026, 12, 10, tzinfo=UTC)
    kg.add_edge("svc:db", "impacts", "svc:api", valid_from=t0, tenant_id="tenant-x")
    kg.add_edge("svc:api", "impacts", "svc:gateway", valid_from=t0, tenant_id="tenant-x")
    kg.add_edge("svc:db", "impacts", "svc:other", valid_from=t0, tenant_id="tenant-y")

    blast_x = kg.traverse_blast_radius("tenant-x", "svc:db", max_depth=3, as_of=t0)
    assert blast_x.depths == {"svc:api": 1, "svc:gateway": 2}
    assert "svc:other" not in blast_x.affected_entities


@pytest.mark.asyncio
async def test_model_router_wires_context_cache_ewma_failover_and_tenant_budget() -> None:
    from services.ops_agent_service.model_router import ModelRouter

    now = [100.0]
    opt = ModelRouterOptimizer(
        context_cache_enabled=True,
        ewma_latency_ms_limit=5000.0,
        daily_budget_usd=0.50,
        clock=lambda: now[0],
        day_provider=lambda: "2026-12-10",
    )
    router = ModelRouter(models=["model-a", "model-b"], optimizer=opt, clock=lambda: now[0])
    sys_prompt = "You are OpsSupervisor managing production SRE. " * 10

    async def _invoke(model_id: str) -> str:
        return f"ok:{model_id}"

    # 1. Context cache miss then hit + spend tracking
    r1 = await router.execute(_invoke, tenant_id="t1", estimated_cost_usd=0.20, system_prompt=sys_prompt)
    r2 = await router.execute(_invoke, tenant_id="t1", estimated_cost_usd=0.20, system_prompt=sys_prompt)
    assert r1.model_used == "model-a" and r1.context_cache_id is not None and r1.context_cache_hit is False
    assert r2.context_cache_hit is True and r2.context_cache_id == r1.context_cache_id

    # 2. EWMA latency proactive failover moves slow model-a behind healthy model-b
    for _ in range(4):
        opt.record_latency("model-a", 9200.0)
    opt.record_latency("model-b", 400.0)
    r3 = await router.execute(_invoke, tenant_id="t1", estimated_cost_usd=0.05)
    assert r3.model_used == "model-b"

    # 3. Daily tenant budget exceeded blocks execution
    with pytest.raises(TenantBudgetExceededError):
        await router.execute(_invoke, tenant_id="t1", estimated_cost_usd=0.20)


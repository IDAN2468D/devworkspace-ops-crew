"""Phase 21: MCP Gateway tools & HTTP/In-Memory clients for memory_consolidation_service (:8012)."""

from __future__ import annotations

import os
import re
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from shared.schemas_phase21 import MemoryFact, MemoryForgetRequest, MemoryQueryRequest

VALID_MEMORY_CATEGORIES: frozenset[str] = frozenset({"episodic", "semantic", "procedural", "preference", "decision"})
MEMORY_HITL_POLICIES: dict[str, dict[str, Any]] = {
    "memory_forget_fact": {"action_type": "memory_forget_fact", "risk_level": "MEDIUM", "ttl_seconds": 900, "allow_auto_approve": False},
}
_SECRET_QUERY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,})\b"),
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I),
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"(password|secret|api_key)\s*[:=]\s*\S+", re.I),
)


def _validate_fact_id(fact_id: str) -> str:
    clean = (fact_id or "").strip()
    if not clean or len(clean) > 128 or ".." in clean or any(ch in clean for ch in ("/", "\\", "?", "#")) or any(ord(ch) < 32 for ch in clean):
        raise ValueError("Invalid memory fact_id.")
    return clean


def _validate_category(category: str | None) -> str | None:
    if not category:
        return None
    norm = category.strip().lower()
    if norm not in VALID_MEMORY_CATEGORIES:
        raise ValueError(f"Unsupported memory category '{norm}'.")
    return norm


def _reject_sensitive_query(query: str) -> str:
    text = (query or "").strip()
    if any(p.search(text) for p in _SECRET_QUERY_PATTERNS):
        raise ValueError("Sensitive secrets or PII are rejected in memory queries.")
    return text


class MemoryClientProtocol(Protocol):
    async def search(self, request: MemoryQueryRequest) -> dict[str, Any]: ...
    async def list_facts(self, *, tenant_id: str = "default", category: str | None = None, include_superseded: bool = False, limit: int = 50) -> dict[str, Any]: ...
    async def forget_fact(self, fact_id: str, request: MemoryForgetRequest) -> dict[str, Any]: ...


class InMemoryMemoryConsolidationClient:
    """Offline deterministic memory client with strict tenant_id isolation."""

    def __init__(self, facts: list[MemoryFact] | None = None) -> None:
        seed = facts if facts is not None else [MemoryFact(
            id="mem-sample-001", tenant_id="default", category="preference",
            subject_key="reply_language", fact_text="User prefers concise Hebrew replies",
            confidence=0.95, decay_score=0.98, source_ref="seed",
        )]
        self.facts: dict[str, MemoryFact] = {f.id: f.model_copy(deep=True) for f in seed}

    async def search(self, request: MemoryQueryRequest) -> dict[str, Any]:
        q = _reject_sensitive_query(request.query).lower()
        cat = _validate_category(request.category)
        clamped = max(1, min(int(request.limit), 200))
        items = [
            f for f in self.facts.values()
            if f.tenant_id == request.tenant_id
            and (cat is None or f.category == cat)
            and (request.include_superseded or f.superseded_by is None)
            and f.decay_score >= request.min_decay_score
            and (not q or q in f.fact_text.lower() or q in f.subject_key.lower())
        ]
        items.sort(key=lambda f: f.decay_score * f.confidence, reverse=True)
        top = items[:clamped]
        return {"tenant_id": request.tenant_id, "count": len(top), "facts": [f.model_dump(mode="json") for f in top], "mode": "in_memory_fallback"}

    async def list_facts(self, *, tenant_id: str = "default", category: str | None = None, include_superseded: bool = False, limit: int = 50) -> dict[str, Any]:
        cat = _validate_category(category)
        clamped = max(1, min(int(limit), 200))
        items = [
            f for f in self.facts.values()
            if f.tenant_id == tenant_id and (cat is None or f.category == cat) and (include_superseded or f.superseded_by is None)
        ][:clamped]
        return {"tenant_id": tenant_id, "count": len(items), "facts": [f.model_dump(mode="json") for f in items], "mode": "in_memory_fallback"}

    async def forget_fact(self, fact_id: str, request: MemoryForgetRequest) -> dict[str, Any]:
        clean_id = _validate_fact_id(fact_id)
        fact = self.facts.get(clean_id)
        if fact is None or fact.tenant_id != request.tenant_id:
            return {"status": "not_found", "fact_id": clean_id, "tenant_id": request.tenant_id, "mode": "in_memory_fallback"}
        del self.facts[clean_id]
        return {
            "status": "purged", "fact_id": clean_id, "tenant_id": request.tenant_id,
            "category": fact.category, "subject_key": fact.subject_key,
            "reason": request.reason, "requested_by": request.requested_by,
            "hitl_approval_id": request.hitl_approval_id, "mode": "in_memory_fallback",
        }


class MemoryConsolidationClient:
    """Async HTTP client talking to memory_consolidation_service (:8012)."""

    def __init__(self, base_url: str, timeout_seconds: float = 15.0) -> None:
        self.base_url, self.timeout_seconds = base_url.rstrip("/"), timeout_seconds

    async def search(self, request: MemoryQueryRequest) -> dict[str, Any]:
        _reject_sensitive_query(request.query)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(f"{self.base_url}/api/v1/memory/search", json=request.model_dump(mode="json"), headers={"X-Tenant-ID": request.tenant_id})
            resp.raise_for_status()
            return resp.json()

    async def list_facts(self, *, tenant_id: str = "default", category: str | None = None, include_superseded: bool = False, limit: int = 50) -> dict[str, Any]:
        params: dict[str, Any] = {"tenant_id": tenant_id, "include_superseded": include_superseded, "limit": max(1, min(int(limit), 200))}
        if cat := _validate_category(category):
            params["category"] = cat
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.get(f"{self.base_url}/api/v1/memory/facts", params=params, headers={"X-Tenant-ID": tenant_id})
            resp.raise_for_status()
            return resp.json()

    async def forget_fact(self, fact_id: str, request: MemoryForgetRequest) -> dict[str, Any]:
        clean_id = _validate_fact_id(fact_id)
        url = f"{self.base_url}/api/v1/memory/facts/{quote(clean_id, safe='')}"
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.request("DELETE", url, json=request.model_dump(mode="json"), headers={"X-Tenant-ID": request.tenant_id})
            resp.raise_for_status()
            return resp.json()


def get_memory_consolidation_client() -> MemoryClientProtocol:
    enabled = os.getenv("MEMORY_CONSOLIDATION_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("MEMORY_CONSOLIDATION_SERVICE_URL", "").strip()
    if enabled and url:
        return MemoryConsolidationClient(url, timeout_seconds=float(os.getenv("MEMORY_CONSOLIDATION_TIMEOUT_SECONDS", "15.0")))
    return InMemoryMemoryConsolidationClient()


async def memory_search_consolidated(
    query: str = "", category: str | None = None, include_superseded: bool = False,
    min_decay_score: float = 0.0, limit: int = 20, tenant_id: str = "default",
    *, client: MemoryClientProtocol | None = None,
) -> dict[str, Any]:
    """Read-Only tool: search tenant-scoped consolidated episodic/semantic memory facts."""
    req = MemoryQueryRequest(tenant_id=tenant_id, query=_reject_sensitive_query(query), category=_validate_category(category), include_superseded=include_superseded, min_decay_score=min_decay_score, limit=max(1, min(int(limit), 200)))
    return await (client or get_memory_consolidation_client()).search(req)


async def memory_list_facts(
    category: str | None = None, include_superseded: bool = False, limit: int = 50,
    tenant_id: str = "default", *, client: MemoryClientProtocol | None = None,
) -> dict[str, Any]:
    """Read-Only tool: list tenant-scoped consolidated memory facts."""
    return await (client or get_memory_consolidation_client()).list_facts(
        tenant_id=tenant_id, category=category, include_superseded=include_superseded, limit=limit,
    )


async def memory_forget_fact(
    fact_id: str, reason: str = "user_requested_forget", requested_by: str = "user",
    hitl_approval_id: str | None = None, tenant_id: str = "default",
    *, client: MemoryClientProtocol | None = None,
) -> dict[str, Any]:
    """MEDIUM HITL tool: purge a tenant-scoped consolidated memory fact."""
    clean_id = _validate_fact_id(fact_id)
    req = MemoryForgetRequest(tenant_id=tenant_id, reason=reason, requested_by=requested_by, hitl_approval_id=hitl_approval_id)
    res = await (client or get_memory_consolidation_client()).forget_fact(clean_id, req)
    return {**res, "requires_hitl": True, "hitl_policy": MEMORY_HITL_POLICIES["memory_forget_fact"]}

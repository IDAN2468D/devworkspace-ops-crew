"""Agno Learned Memory backed by ChromaDB (`learned_ops_memory`) with HITL gate."""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import uuid4

import httpx

from services.ops_agent_service.config import get_ops_settings
from shared.schemas import DomainEvent
from shared.schemas_phase7 import LearnedInsight, LearningDomain
from shared.schemas_phase9 import HitlFeedbackDistillation

logger = logging.getLogger(__name__)
COLLECTION_NAME = "learned_ops_memory"
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_\u0590-\u05ff]+")


def _tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text or "") if len(tok) > 1}


class LearnedMemoryStore:
    """Tenant-isolated operational learning store with ChromaDB + In-Memory fallback."""

    def __init__(
        self,
        *,
        use_chroma: bool = False,
        chroma_host: str = "chromadb",
        chroma_port: int = 8000,
        hitl_service_url: str | None = None,
    ) -> None:
        settings = get_ops_settings()
        self.hitl_service_url = (hitl_service_url or settings.hitl_service_url).rstrip("/")
        self._collection: Any = None
        self._records: dict[str, LearnedInsight] = {}
        self._pending_proposals: dict[str, LearnedInsight] = {}
        if use_chroma:
            self._connect_chroma(chroma_host, chroma_port)

    def _connect_chroma(self, host: str, port: int) -> None:
        try:
            import chromadb

            self._collection = chromadb.HttpClient(host=host, port=port).get_or_create_collection(name=COLLECTION_NAME)
        except Exception as exc:
            logger.warning("ChromaDB unavailable (%s); using in-memory fallback", exc)
            self._collection = None

    @property
    def backend(self) -> str:
        return "chromadb" if self._collection is not None else "memory"

    def propose_learning(
        self,
        *,
        title: str,
        domain: LearningDomain,
        actionable_rule: str,
        source_run_id: str,
        tenant_id: str = "default",
        agent_name: str = "IncidentSREAgent",
    ) -> dict[str, Any]:
        """Submit `save_learning` (MEDIUM risk) to hitl-service. Never writes directly."""
        insight = LearnedInsight(
            title=title,
            domain=domain,
            actionable_rule=actionable_rule,
            source_run_id=source_run_id,
            approved_by=None,
            tenant_id=tenant_id,
        )
        req_body = {
            "agent_name": agent_name,
            "action_type": "save_learning",
            "summary": f"שמירת תובנה תפעולית ({domain}): {title}",
            "payload": {"risk_level": "MEDIUM", "tenant_id": tenant_id, "insight": insight.model_dump(mode="json")},
        }
        backend = "hitl_service"
        try:
            resp = httpx.post(f"{self.hitl_service_url}/api/v1/hitl/enqueue", json=req_body, timeout=5.0)
            resp.raise_for_status()
            action_id = str(resp.json().get("action_id") or f"hitl_{uuid4().hex[:10]}")
        except Exception:
            action_id = f"hitl_local_{uuid4().hex[:10]}"
            backend = "memory_fallback"

        self._pending_proposals[action_id] = insight
        return {
            "status": "pending_hitl", "action_type": "save_learning", "risk_level": "MEDIUM",
            "action_id": action_id, "backend": backend, "insight": insight.model_dump(mode="json"),
        }

    def commit_approved_learning(
        self, insight: LearnedInsight | dict[str, Any], *, approved_by: str, action_id: str | None = None
    ) -> LearnedInsight:
        """Persist a learning ONLY after explicit HITL approval."""
        approver = (approved_by or "").strip()
        if not approver:
            raise ValueError("approved_by is required to commit a learned insight")
        model = insight if isinstance(insight, LearnedInsight) else LearnedInsight.model_validate(insight)
        approved = model.model_copy(update={"approved_by": approver})
        if action_id:
            self._pending_proposals.pop(action_id, None)
        if self._collection is not None:
            try:
                self._collection.upsert(
                    ids=[approved.learning_id],
                    documents=[f"{approved.title}\n{approved.actionable_rule}"],
                    metadatas=[approved.model_dump(mode="json")],
                )
            except Exception:
                self._collection = None
        self._records[approved.learning_id] = approved
        return approved

    def search_learnings(
        self, query: str, *, domain: LearningDomain | None = None, tenant_id: str = "default", top_k: int = 3
    ) -> list[LearnedInsight]:
        """Search approved learnings scoped strictly to ``tenant_id`` and optional ``domain``."""
        if top_k <= 0:
            return []
        if self._collection is not None:
            try:
                where: dict[str, Any] = (
                    {"$and": [{"tenant_id": tenant_id}, {"domain": domain}]} if domain else {"tenant_id": tenant_id}
                )
                res = self._collection.query(query_texts=[query or "ops"], n_results=top_k, where=where)
                metas = (res.get("metadatas") or [[]])[0]
                return [LearnedInsight.model_validate(m) for m in metas if m]
            except Exception:
                self._collection = None

        candidates = [
            r
            for r in self._records.values()
            if r.tenant_id == tenant_id and r.approved_by is not None and (domain is None or r.domain == domain)
        ]
        if not query.strip():
            candidates.sort(key=lambda r: r.created_at, reverse=True)
            return candidates[:top_k]

        q_tokens = _tokenize(query)
        scored = [
            (len(q_tokens & _tokenize(f"{r.title} {r.actionable_rule}")), r.created_at.timestamp(), r)
            for r in candidates
            if (q_tokens & _tokenize(f"{r.title} {r.actionable_rule}"))
            or query.lower() in f"{r.title} {r.actionable_rule}".lower()
        ]
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in scored[:top_k]]

    def list_learnings(
        self, *, domain: LearningDomain | None = None, tenant_id: str = "default", limit: int = 20
    ) -> list[LearnedInsight]:
        return self.search_learnings("", domain=domain, tenant_id=tenant_id, top_k=limit)

    def propose_from_distillation(
        self, distillation: HitlFeedbackDistillation | dict[str, Any], *, tenant_id: str = "default"
    ) -> dict[str, Any]:
        """Turn `hitl.feedback.distilled` into an HITL-gated `save_learning` proposal (no auto-write)."""
        model = distillation if isinstance(distillation, HitlFeedbackDistillation) else HitlFeedbackDistillation.model_validate(distillation)
        name = model.agent_name.lower()
        domain: LearningDomain = (
            "security" if any(k in name for k in ("security", "appsec", "falsifier"))
            else "finops" if any(k in name for k in ("finops", "finance", "market", "expense", "cashflow"))
            else "code_review" if any(k in name for k in ("pr", "review", "code", "ci"))
            else "sre" if any(k in name for k in ("sre", "incident")) else "workspace"
        )
        return self.propose_learning(
            title=f"HITL {model.decision}: {model.agent_name} ({model.action_id})",
            domain=domain, actionable_rule=model.proposed_rule,
            source_run_id=model.eval_candidate_id, tenant_id=tenant_id, agent_name=model.agent_name,
        )


async def handle_hitl_feedback_distilled(
    _topic: str, event: DomainEvent | dict[str, Any], *, store: LearnedMemoryStore | None = None
) -> dict[str, Any]:
    """Kafka consumer for `hitl.feedback.distilled` -> HITL-gated `save_learning` (MEDIUM)."""
    payload = event.payload if isinstance(event, DomainEvent) else (event.get("payload", event) if isinstance(event, dict) else {})
    tenant_id = str(payload.get("tenant_id") or getattr(event, "tenant_id", None) or "default")
    return (store or learned_memory_store).propose_from_distillation(payload, tenant_id=tenant_id)


_s = get_ops_settings()
learned_memory_store = LearnedMemoryStore(
    use_chroma=_s.learned_memory_use_chroma,
    chroma_host=_s.chroma_host,
    chroma_port=_s.chroma_port,
    hitl_service_url=_s.hitl_service_url,
)

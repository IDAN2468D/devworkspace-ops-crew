"""Optional ChromaDB vector sync adapter (graceful no-op when disabled/offline)."""

from __future__ import annotations

import logging
from typing import Any

from shared.schemas_phase21 import MemoryFact

logger = logging.getLogger(__name__)


class ChromaSyncAdapter:
    """Optional ChromaDB vector sync adapter (graceful no-op when disabled/offline)."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        persist_dir: str = "./data/chroma_memory",
        collection_name: str = "consolidated_memories",
        client: Any | None = None,
    ) -> None:
        self.enabled = enabled
        self.persist_dir = persist_dir
        self.collection_name = collection_name
        self._collection: Any | None = client

    def _get_collection(self) -> Any | None:
        if self._collection is not None:
            return self._collection
        if not self.enabled:
            return None
        try:
            import chromadb

            self._collection = chromadb.PersistentClient(
                path=self.persist_dir,
            ).get_or_create_collection(name=self.collection_name)
            return self._collection
        except Exception as exc:
            logger.warning("ChromaDB sync unavailable (%s); continuing offline", exc)
            return None

    def _run_chroma(self, op: str, fn: Any) -> bool:
        col = self._get_collection()
        if col is None:
            return False
        try:
            fn(col)
            return True
        except Exception as exc:
            logger.warning("ChromaDB %s failed: %s", op, exc)
            return False

    def upsert(self, fact: MemoryFact) -> bool:
        meta = {
            "tenant_id": fact.tenant_id,
            "category": fact.category,
            "subject_key": fact.subject_key,
        }
        return self._run_chroma(
            f"upsert {fact.id}",
            lambda col: col.upsert(ids=[fact.id], documents=[fact.fact_text], metadatas=[meta]),
        )

    def delete(self, fact_id: str) -> bool:
        return self._run_chroma(f"delete {fact_id}", lambda col: col.delete(ids=[fact_id]))

from pathlib import Path
from typing import Any

import chromadb

from services.rag_service.chunker import build_parent_child_chunks
from services.rag_service.config import get_rag_settings
from shared.schemas import RAGChunk

settings = get_rag_settings()


class DriveRAGStore:
    """Persistent ChromaDB vector store with Parent-Child chunking for SPEC/PRD & code docs."""

    def __init__(
        self,
        persist_dir: str | None = None,
        collection_name: str | None = None,
    ) -> None:
        persist_path = Path(persist_dir or settings.chroma_persist_dir)
        persist_path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(persist_path))
        self._collection = self._client.get_or_create_collection(
            name=collection_name or settings.chroma_collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        self._parent_store: dict[str, str] = {}

    def delete_document(self, doc_id: str) -> int:
        """Delete all indexed child chunks and parent entries associated with doc_id."""
        try:
            existing = self._collection.get(where={"doc_id": doc_id})
            ids = list(existing.get("ids") or [])
        except Exception:
            ids = []
        if ids:
            self._collection.delete(ids=ids)
        stale_parents = [pid for pid in self._parent_store if pid.startswith(f"{doc_id}::parent_")]
        for pid in stale_parents:
            self._parent_store.pop(pid, None)
        return len(ids)

    def upsert_document(
        self,
        doc_id: str,
        title: str,
        content: str,
        project: str = "general",
        source_url: str | None = None,
    ) -> int:
        child_chunks = build_parent_child_chunks(doc_id=doc_id, title=title, content=content)
        if not child_chunks:
            return 0
        self.delete_document(doc_id)
        ids = [c.chunk_id for c in child_chunks]
        documents = [c.text for c in child_chunks]
        metadatas: list[dict[str, Any]] = []
        for c in child_chunks:
            self._parent_store[c.parent_id] = c.parent_text
            metadatas.append(
                {
                    "doc_id": doc_id,
                    "title": title,
                    "project": project,
                    "source_url": source_url or "",
                    "chunk_index": c.chunk_index,
                    "parent_id": c.parent_id,
                    "section_title": c.section_title,
                    "parent_text": c.parent_text,
                }
            )
        self._collection.upsert(ids=ids, documents=documents, metadatas=metadatas)
        return len(child_chunks)

    def search(
        self,
        query: str,
        top_k: int = 4,
        project: str | None = None,
        *,
        return_parent: bool = True,
    ) -> list[RAGChunk]:
        count = self._collection.count()
        if count == 0:
            return []
        where_filter = {"project": project} if project else None
        fetch_k = min(max(top_k * 3, top_k), count)
        raw = self._collection.query(
            query_texts=[query],
            n_results=fetch_k,
            where=where_filter,
        )
        ids = raw.get("ids", [[]])[0]
        docs = raw.get("documents", [[]])[0]
        metas = raw.get("metadatas", [[]])[0]
        distances = raw.get("distances", [[]])[0]

        results: list[RAGChunk] = []
        seen_parents: set[str] = set()
        for chunk_id, text, meta, dist in zip(ids, docs, metas, distances, strict=False):
            parent_id = str(meta.get("parent_id") or chunk_id)
            if return_parent and parent_id in seen_parents:
                continue
            seen_parents.add(parent_id)
            resolved_text = text
            if return_parent:
                resolved_text = str(meta.get("parent_text") or self._parent_store.get(parent_id) or text)
            results.append(
                RAGChunk(
                    chunk_id=chunk_id,
                    title=str(meta.get("title", "Untitled")),
                    project=str(meta.get("project", "general")),
                    text=resolved_text,
                    distance=round(float(dist), 4) if dist is not None else None,
                )
            )
            if len(results) >= top_k:
                break
        return results

    def seed_sample_specs_if_empty(self) -> list[dict[str, Any]]:
        if self._collection.count() > 0:
            return []
        samples = [
            {
                "doc_id": "drv_spec_001",
                "title": "DevWorkspace_SPEC_v1.md",
                "project": "devworkspace-ops-crew",
                "content": (
                    "DevWorkspace Ops Crew Microservices SPEC: "
                    "All write actions pass through hitl-service. "
                    "Domain events flow through Apache Kafka and are indexed in real time by search-service into Elasticsearch."
                ),
            },
            {
                "doc_id": "drv_spec_002",
                "title": "MCP_AI_IDE_Core_Architecture.md",
                "project": "mcp-ai-ide-core",
                "content": (
                    "mcp-ai-ide-core uses 4 MCP servers, ChromaDB RAG for codebase context, "
                    "and strict HITL security checks in test_hitl_gate.py before shell or git writes."
                ),
            },
        ]
        for doc in samples:
            self.upsert_document(**doc)
        return samples

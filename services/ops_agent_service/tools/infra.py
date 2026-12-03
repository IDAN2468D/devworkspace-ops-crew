import json
import logging

import httpx
from pydantic import BaseModel, Field

from services.ops_agent_service.mcp_client import MCPRecursionError
from services.ops_agent_service.tools.registry import (
    _get_unified_mcp_client,
    enforce_tool_rbac,
    settings,
    validate_tool_args,
)

logger = logging.getLogger(__name__)


class RagSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    project: str | None = None
    top_k: int = Field(default=4, ge=1, le=50)


class EsSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    project: str | None = None
    size: int = Field(default=5, ge=1, le=50)


class HybridSearchArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    project: str | None = None
    top_k: int = Field(default=5, ge=1, le=50)


class IndexDocArgs(BaseModel):
    doc_id: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    content: str = Field(..., min_length=1, max_length=100000)
    project: str = Field(default="general", min_length=1, max_length=100)


def search_project_specs_rag(query: str, project: str | None = None, top_k: int = 4) -> str:
    """Semantic search over indexed SPEC docs via rag-service."""
    enforce_tool_rbac("search_project_specs_rag")
    args = validate_tool_args(RagSearchArgs, query=query, project=project, top_k=top_k)
    params: dict[str, str | int] = {"q": args.query, "top_k": args.top_k}
    if args.project:
        params["project"] = args.project
    resp = httpx.get(f"{settings.rag_service_url}/api/v1/rag/search", params=params, timeout=10.0)
    resp.raise_for_status()
    return resp.text


def search_specs_elasticsearch(query: str, project: str | None = None, size: int = 5) -> str:
    """Full-text keyword search over SPEC docs via search-service (Elasticsearch)."""
    enforce_tool_rbac("search_specs_elasticsearch")
    args = validate_tool_args(EsSearchArgs, query=query, project=project, size=size)
    params: dict[str, str | int] = {"q": args.query, "size": args.size}
    if args.project:
        params["project"] = args.project
    resp = httpx.get(f"{settings.search_service_url}/api/v1/search/specs", params=params, timeout=10.0)
    resp.raise_for_status()
    return resp.text


def search_hybrid_specs(query: str, project: str | None = None, top_k: int = 5) -> str:
    """Hybrid search (Elasticsearch BM25 + ChromaDB semantic RRF) via Unified MCP Gateway or search-service."""
    enforce_tool_rbac("search_hybrid_specs")
    args = validate_tool_args(HybridSearchArgs, query=query, project=project, top_k=top_k)
    if settings.use_unified_mcp_gateway:
        try:
            result = _get_unified_mcp_client().call_tool_sync(
                "search_workspace_hybrid",
                {"query": args.query, "top_k": args.top_k},
            )
            return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        except MCPRecursionError:
            raise
        except Exception as exc:
            logger.warning(
                "Unified MCP gateway unavailable for search_hybrid_specs (%s); falling back to direct HTTP",
                exc,
            )
    params: dict[str, str | int] = {"q": args.query, "top_k": args.top_k}
    if args.project:
        params["project"] = args.project
    resp = httpx.get(f"{settings.search_service_url}/api/v1/search/hybrid", params=params, timeout=10.0)
    resp.raise_for_status()
    return resp.text


def index_doc_to_rag(doc_id: str, title: str, content: str, project: str = "general") -> str:
    """Index or update a document via Unified MCP Gateway or rag-service."""
    enforce_tool_rbac("index_doc_to_rag")
    args = validate_tool_args(
        IndexDocArgs, doc_id=doc_id, title=title, content=content, project=project,
    )
    payload = {
        "doc_id": args.doc_id,
        "title": args.title,
        "content": args.content,
        "project": args.project,
    }
    if settings.use_unified_mcp_gateway:
        try:
            data = _get_unified_mcp_client().call_tool_sync("index_spec_document", payload)
            if isinstance(data, dict):
                return f"Indexed '{args.title}' ({args.doc_id}) via rag-service ({data.get('chunks_indexed', 0)} chunks)."
            return str(data)
        except MCPRecursionError:
            raise
        except Exception as exc:
            logger.warning(
                "Unified MCP gateway unavailable for index_doc_to_rag (%s); falling back to direct HTTP",
                exc,
            )
    resp = httpx.post(
        f"{settings.rag_service_url}/api/v1/rag/ingest",
        json=payload,
        timeout=10.0,
    )
    resp.raise_for_status()
    data = resp.json()
    return f"Indexed '{args.title}' ({args.doc_id}) via rag-service ({data.get('chunks_indexed', 0)} chunks)."

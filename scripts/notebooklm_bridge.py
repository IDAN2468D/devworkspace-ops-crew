#!/usr/bin/env python3
"""Read-Only local HTTP bridge for NotebookLM MCP (port 8899, Bearer-authenticated)."""

from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="NotebookLM Local Bridge", version="1.0.0")


class QueryBody(BaseModel):
    method: str = "notebooklm/query"
    query: str = Field(..., min_length=1, max_length=500)
    notebook_id: str = ""


def _load_env_token() -> str:
    tok = os.getenv("MCP_NOTEBOOKLM_TOKEN", "").strip()
    if tok:
        return tok
    env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as fh:
            for line in fh:
                t = line.strip()
                if t.startswith("MCP_NOTEBOOKLM_TOKEN="):
                    return t.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _verify_bearer(authorization: str | None) -> None:
    expected = _load_env_token()
    if not expected:
        raise HTTPException(status_code=503, detail="MCP_NOTEBOOKLM_TOKEN is not configured")
    raw = (authorization or "").strip()
    if not raw.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    provided = raw[7:].strip()
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid Bearer token")


def _load_tokens() -> Any | None:
    try:
        from notebooklm_mcp.auth import load_cached_tokens

        return load_cached_tokens()
    except Exception:
        return None


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "service": "notebooklm-local-bridge",
        "status": "ok",
        "auth_cached": _load_tokens() is not None,
    }


@app.post("/query")
def query_notebooklm_live(
    body: QueryBody,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Execute a Read-Only query against cached NotebookLM session."""
    _verify_bearer(authorization)
    tokens = _load_tokens()
    if tokens is None:
        raise HTTPException(
            status_code=503,
            detail="NOTEBOOKLM_AUTH_REQUIRED: run 'notebooklm-mcp-auth' once in your terminal.",
        )

    from notebooklm_mcp.api_client import NotebookLMClient

    base_url = os.getenv("NOTEBOOKLM_BASE_URL", "https://notebook.google.com").rstrip("/")
    NotebookLMClient.BASE_URL = base_url
    NotebookLMClient.BATCHEXECUTE_URL = f"{base_url}/_/LabsTailwindUi/data/batchexecute"

    try:
        client = NotebookLMClient(
            cookies=tokens.cookies,
            csrf_token=tokens.csrf_token,
            session_id=tokens.session_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"NOTEBOOKLM_AUTH_EXPIRED: {exc}",
        ) from exc
    try:
        notebook_id = body.notebook_id.strip()
        notebook_title = notebook_id or "default"
        if not notebook_id:
            notebooks = client.list_notebooks()
            if not notebooks:
                raise HTTPException(status_code=404, detail="No NotebookLM notebooks found.")
            notebook_id = str(notebooks[0].id)
            notebook_title = str(getattr(notebooks[0], "title", notebook_id))
        result = client.query(notebook_id=notebook_id, query_text=body.query.strip()) or {}
        answer = str(result.get("answer") or "")
        raw_refs = result.get("references") or result.get("citations") or []
        citations = [
            {
                "source_title": str(r.get("title") or r.get("source_title") or notebook_title),
                "excerpt": str(r.get("text") or r.get("excerpt") or answer[:300]),
                "notebook_id": notebook_id,
            }
            for r in raw_refs[:5]
            if isinstance(r, dict)
        ]
        if not citations and answer:
            citations = [{"source_title": notebook_title, "excerpt": answer[:400], "notebook_id": notebook_id}]
        return {"ok": True, "notebook_id": notebook_id, "answer": answer, "citations": citations}
    finally:
        client.close()


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("NOTEBOOKLM_BRIDGE_HOST", "127.0.0.1")
    port = int(os.getenv("NOTEBOOKLM_BRIDGE_PORT", "8899"))
    uvicorn.run(app, host=host, port=port)

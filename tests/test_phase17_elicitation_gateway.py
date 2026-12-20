"""Phase 17 Track 1 tests: MCP URL-mode elicitation & header-driven gateway middleware."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from services.api_gateway.mcp_routing_middleware import MCPResponseCache, MCPRoutingMiddleware
from services.api_gateway.rate_limit import SlidingWindowRateLimiter
from services.mcp_server_service import elicitation_store as elicit
from services.mcp_server_service import server as mcp_server
from shared.auth_utils import create_jwt_token

H26 = {"MCP-Protocol-Version": "2026-07-28"}


@pytest.fixture(autouse=True)
def reset_elicitation_store() -> None:
    elicit.ELICITATION_STORE.reset()


@pytest.mark.asyncio
async def test_form_mode_blocks_secret_fields_and_url_mode_allows() -> None:
    store = elicit.InMemoryElicitationStore(hmac_secret="test-secret-key-123", default_ttl_seconds=300)
    for bad_field in ("password", "api_key", "access_token", "client_secret"):
        with pytest.raises(ValueError, match="forbidden in 'form' mode"):
            await store.create_form_elicitation(
                "tenant-a",
                {"type": "object", "properties": {bad_field: {"type": "string"}}},
                purpose="Collect secret",
            )

    safe_form = await store.create_form_elicitation(
        "tenant-a",
        {"type": "object", "properties": {"project_name": {"type": "string"}}},
        purpose="Select project",
    )
    assert safe_form.mode == "form" and len(safe_form.signature) == 64

    url_state = await store.create_url_elicitation(
        "tenant-a",
        "https://auth.example.com/oauth/start",
        purpose="OAuth token consent",
    )
    assert url_state.mode == "url" and url_state.url == "https://auth.example.com/oauth/start"
    assert elicit.verify_request_state_signature(url_state, "test-secret-key-123") is True
    assert elicit.verify_request_state_signature(url_state, "wrong-secret") is False

    with pytest.raises(ValueError, match="Invalid elicitation URL"):
        await store.create_url_elicitation("tenant-a", "javascript:alert(1)", purpose="bad")


@pytest.mark.asyncio
async def test_consume_elicitation_idempotent_tenant_and_expiry() -> None:
    store = elicit.InMemoryElicitationStore(hmac_secret="secret-xyz", default_ttl_seconds=300)
    state = await store.create_url_elicitation("tenant-a", "https://auth.example.com/login", "Login")

    first = await store.consume_elicitation_response(state.request_id, "tenant-a", "accept", {"api_key": "raw-secret", "ok": True})
    assert first["ok"] is True and first["idempotent"] is False
    assert first["content"]["api_key"] == "[REDACTED]" and first["content"]["ok"] is True

    replay = await store.consume_elicitation_response(state.request_id, "tenant-a", "accept", {"ok": True})
    assert replay["ok"] is True and replay["idempotent"] is True

    with pytest.raises(ValueError, match="already consumed"):
        await store.consume_elicitation_response(state.request_id, "tenant-a", "decline")

    state2 = await store.create_url_elicitation("tenant-a", "https://auth.example.com/login2", "Cancel test")
    with pytest.raises(PermissionError, match="Cross-tenant"):
        await store.consume_elicitation_response(state2.request_id, "tenant-b", "cancel")

    cancelled = await store.consume_elicitation_response(state2.request_id, "tenant-a", "cancel")
    assert cancelled["action"] == "cancel" and cancelled["idempotent"] is False

    # Tampered signature rejection
    tampered = state2.model_copy(update={"signature": "0" * 64})
    await store._save(tampered, 60)
    with pytest.raises(PermissionError, match="HMAC signature"):
        await store.consume_elicitation_response(state2.request_id, "tenant-a", "cancel")

    # Expired TTL rejection
    exp_state = await store.create_url_elicitation("tenant-a", "https://auth.example.com/exp", "Exp", ttl_seconds=1)
    past = datetime.now(UTC) - timedelta(seconds=10)
    raw = exp_state.model_copy(update={"expires_at": past}).model_dump_json()
    store._memory[store._key(exp_state.request_id)] = (raw, 0.0)
    with pytest.raises(LookupError, match="not found or expired"):
        await store.consume_elicitation_response(exp_state.request_id, "tenant-a", "accept")


def test_mcp_server_elicitation_rpc_and_mrtr_url_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server.settings, "auth_required", False)
    fake_tool = {
        "fn": lambda **_: {"ok": True},
        "required_roles": ("developer", "admin"),
        "inputSchema": {"type": "object", "required": ["api_key", "env"], "properties": {"api_key": {"type": "string"}, "env": {"type": "string"}}},
    }
    monkeypatch.setitem(mcp_server.TOOL_REGISTRY, "phase17_secret_tool", fake_tool)
    with TestClient(mcp_server.app) as client:
        bad_form = client.post(
            "/mcp",
            headers={**H26, "X-Tenant-ID": "tenant-a"},
            json={"jsonrpc": "2.0", "id": 1, "method": "elicitation/create", "params": {"mode": "form", "schema": {"properties": {"token": {"type": "string"}}}}},
        )
        assert bad_form.status_code == 400 and "url" in bad_form.text

        ok_url = client.post(
            "/mcp",
            headers={**H26, "X-Tenant-ID": "tenant-a"},
            json={"jsonrpc": "2.0", "id": 2, "method": "elicitation/create", "params": {"mode": "url", "url": "https://oauth.example.com/consent", "purpose": "Connect Jira"}},
        )
        assert ok_url.status_code == 200
        req_id = ok_url.json()["result"]["requestState"]["request_id"]

        acc = client.post(
            "/mcp",
            headers={**H26, "X-Tenant-ID": "tenant-a"},
            json={"jsonrpc": "2.0", "id": 3, "method": "elicitation/respond", "params": {"requestId": req_id, "action": "accept"}},
        )
        assert acc.status_code == 200 and acc.json()["result"]["idempotent"] is False

        mrtr = client.post(
            "/mcp",
            headers={**H26, "X-Tenant-ID": "tenant-a"},
            json={"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "phase17_secret_tool", "arguments": {}}},
        )
        assert mrtr.status_code == 200
        res = mrtr.json()["result"]
        assert res["resultType"] == "input_required" and "requestState" in res
        by_field = {item["field"]: item for item in res["inputRequests"]}
        assert by_field["api_key"]["mode"] == "url" and by_field["env"]["mode"] == "form"


def test_gateway_mcp_middleware_rate_limit_cache_and_zero_body_parse() -> None:
    call_log: list[str] = []
    jwt_secret = "phase17-mw-secret-key-at-least-32-bytes"
    gw_settings = SimpleNamespace(
        jwt_secret_key=jwt_secret,
        jwt_algorithm="HS256",
        redis_url="redis://unused:6379/0",
        redis_enabled=False,
        mcp_rate_limit_enabled=True,
        mcp_rate_limit_requests=2,
        mcp_rate_limit_window_seconds=60,
        mcp_cache_enabled=True,
    )
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60, redis_enabled=False)
    cache = MCPResponseCache(redis_enabled=False)
    test_app = FastAPI()

    @test_app.post("/api/v1/mcp/rpc")
    async def stub_mcp(request: Request) -> dict[str, Any]:
        # Request body must arrive completely untouched by middleware
        tenant = request.headers.get("x-tenant-id", "default")
        name = request.headers.get("mcp-name", "")
        call_log.append(f"{tenant}:{name}")
        scope = "global" if name == "global_prompts" else "private"
        ttl = 500 if name != "short_res" else 80
        return {"result": {"tenant": tenant, "name": name, "ttlMs": ttl, "cacheScope": scope, "calls": len(call_log)}}

    test_app.add_middleware(MCPRoutingMiddleware, settings=gw_settings, rate_limiter=limiter, cache=cache)
    tok_a = create_jwt_token("u-a", jwt_secret, algorithm="HS256", role="developer", tenant_id="tenant-a")
    tok_b = create_jwt_token("u-b", jwt_secret, algorithm="HS256", role="developer", tenant_id="tenant-b")

    with TestClient(test_app) as client:
        # Private cache isolation across tenants (JWT overrides spoofed X-Tenant-ID)
        h_a = {"Authorization": f"Bearer {tok_a}", "X-Tenant-ID": "tenant-b", "Mcp-Method": "resources/read", "Mcp-Name": "secret_doc"}
        h_b = {"Authorization": f"Bearer {tok_b}", "Mcp-Method": "resources/read", "Mcp-Name": "secret_doc"}
        r1 = client.post("/api/v1/mcp/rpc", headers=h_a, content=b"{not-parsed-json-rpc")
        r2 = client.post("/api/v1/mcp/rpc", headers=h_a, content=b"{not-parsed-json-rpc")
        assert r1.status_code == 200 and r1.headers["x-mcp-cache"] == "MISS"
        assert r2.status_code == 200 and r2.headers["x-mcp-cache"] == "HIT" and r2.headers["x-mcp-cache-scope"] == "private"
        # Rate limit hit on 3rd call for (tenant-a, secret_doc)
        r3 = client.post("/api/v1/mcp/rpc", headers=h_a, content=b"{not-parsed-json-rpc")
        assert r3.status_code == 429 and "retry-after" in r3.headers
        # Tenant B has its own bucket AND does NOT receive tenant A's private cached response
        rb = client.post("/api/v1/mcp/rpc", headers=h_b, content=b"{not-parsed-json-rpc")
        assert rb.status_code == 200 and rb.headers["x-mcp-cache"] == "MISS"
        assert rb.json()["result"]["calls"] == 2

        # Global scope shared across tenants
        hg_a = {"Authorization": f"Bearer {tok_a}", "Mcp-Method": "prompts/list", "Mcp-Name": "global_prompts"}
        hg_b = {"Authorization": f"Bearer {tok_b}", "Mcp-Method": "prompts/list", "Mcp-Name": "global_prompts"}
        ga = client.post("/api/v1/mcp/rpc", headers=hg_a, content=b"raw")
        gb = client.post("/api/v1/mcp/rpc", headers=hg_b, content=b"raw")
        assert ga.headers["x-mcp-cache"] == "MISS" and gb.headers["x-mcp-cache"] == "HIT" and gb.headers["x-mcp-cache-scope"] == "global"

        # TTL expiration triggers fresh MISS
        hs = {"Authorization": f"Bearer {tok_a}", "Mcp-Method": "resources/read", "Mcp-Name": "short_res"}
        s1 = client.post("/api/v1/mcp/rpc", headers=hs, content=b"raw")
        asyncio.run(asyncio.sleep(0.11))
        s2 = client.post("/api/v1/mcp/rpc", headers=hs, content=b"raw")
        assert s1.headers["x-mcp-cache"] == "MISS" and s2.headers["x-mcp-cache"] == "MISS"

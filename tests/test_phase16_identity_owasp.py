"""Offline unit & API tests for Phase 16 Track 3: RFC 8693, RFC 8707, RFC 9207, SPIFFE, CIMD & OWASP 2026."""

from __future__ import annotations

import time

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from evals.owasp_agentic_2026 import run_owasp_agentic_audit
from services.auth_service.config import get_auth_settings
from services.auth_service.token_exchange_router import router as token_exchange_router
from shared.token_exchange import (
    DEFAULT_ALGORITHM,
    DEFAULT_ISSUER,
    TOKEN_EXCHANGE_GRANT_TYPE,
    exchange_delegated_token,
    issue_subject_token,
    verify_delegated_token,
    verify_spiffe_id,
)

TEST_SECRET = "phase16-offline-hmac-test-secret"
MCP_RESOURCE = "https://mcp.devworkspace.local"


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(token_exchange_router)
    return TestClient(app)


def test_rfc8693_scope_attenuation_and_nested_actor_chain() -> None:
    subject = issue_subject_token(
        "user-101", ["mcp:read", "mcp:write", "ops:read"], secret=TEST_SECRET, extra_claims={"tenant_id": "acme"}
    )
    hop1 = exchange_delegated_token(
        subject, "ops-agent-service", MCP_RESOURCE, ["mcp:read", "ops:read"], ttl_seconds=180, secret=TEST_SECRET
    )
    hop2 = exchange_delegated_token(
        hop1, "mcp-server-service", "https://rag.devworkspace.local", ["mcp:read"], ttl_seconds=60, secret=TEST_SECRET
    )
    claims = verify_delegated_token(
        hop2, "https://rag.devworkspace.local", "mcp:read", DEFAULT_ISSUER, TEST_SECRET
    )
    assert claims["sub"] == "user-101"
    assert claims["tenant_id"] == "acme"
    assert claims["scope"] == "mcp:read"
    assert claims["act"] == {"sub": "mcp-server-service", "act": {"sub": "ops-agent-service"}}


def test_rfc8693_rejects_scope_escalation_and_excessive_ttl() -> None:
    subject = issue_subject_token("user-101", ["mcp:read"], secret=TEST_SECRET)
    with pytest.raises(PermissionError, match="Scope escalation denied"):
        exchange_delegated_token(
            subject, "ops-agent-service", MCP_RESOURCE, ["mcp:read", "mcp:admin"], ttl_seconds=120, secret=TEST_SECRET
        )
    with pytest.raises(PermissionError, match="TTL"):
        exchange_delegated_token(
            subject, "ops-agent-service", MCP_RESOURCE, ["mcp:read"], ttl_seconds=301, secret=TEST_SECRET
        )


def test_rfc8707_resource_mismatch_and_rfc9207_issuer_validation() -> None:
    subject = issue_subject_token("user-202", ["mcp:read"], secret=TEST_SECRET)
    delegated = exchange_delegated_token(
        subject, "ops-agent-service", MCP_RESOURCE, ["mcp:read"], ttl_seconds=120, issuer=DEFAULT_ISSUER, secret=TEST_SECRET
    )
    with pytest.raises(PermissionError, match="RFC 8707 resource mismatch"):
        verify_delegated_token(
            delegated, "https://other.devworkspace.local", "mcp:read", DEFAULT_ISSUER, TEST_SECRET
        )
    with pytest.raises(PermissionError, match="RFC 9207 issuer mismatch"):
        verify_delegated_token(delegated, MCP_RESOURCE, "mcp:read", "https://evil-idp.example", TEST_SECRET)


def test_verify_delegated_token_rejects_expired_and_missing_scope() -> None:
    expired = jwt.encode(
        {
            "sub": "user-303", "iss": DEFAULT_ISSUER, "aud": MCP_RESOURCE, "resource": MCP_RESOURCE,
            "scope": "mcp:read", "iat": int(time.time()) - 120, "exp": int(time.time()) - 10,
        },
        TEST_SECRET,
        algorithm=DEFAULT_ALGORITHM,
    )
    with pytest.raises(PermissionError, match="Invalid or expired"):
        verify_delegated_token(expired, MCP_RESOURCE, "mcp:read", DEFAULT_ISSUER, TEST_SECRET)

    subject = issue_subject_token("user-303", ["mcp:read"], secret=TEST_SECRET)
    delegated = exchange_delegated_token(
        subject, "ops-agent-service", MCP_RESOURCE, ["mcp:read"], ttl_seconds=60, secret=TEST_SECRET
    )
    with pytest.raises(PermissionError, match="Missing required scope"):
        verify_delegated_token(delegated, MCP_RESOURCE, "mcp:write", DEFAULT_ISSUER, TEST_SECRET)


def test_spiffe_id_verification_format_domain_and_allowlist() -> None:
    ok = verify_spiffe_id("spiffe://devworkspace.local/ns/ops-crew/sa/ops-agent-service")
    assert ok.valid is True and ok.namespace == "ops-crew" and ok.service_account == "ops-agent-service"

    bad_fmt = verify_spiffe_id("https://devworkspace.local/ns/ops-crew/sa/ops-agent-service")
    assert bad_fmt.valid is False and bad_fmt.reason == "invalid_spiffe_format"

    bad_domain = verify_spiffe_id("spiffe://untrusted.corp/ns/ops-crew/sa/ops-agent-service")
    assert bad_domain.valid is False and bad_domain.reason.startswith("untrusted_domain:")

    bad_sa = verify_spiffe_id("spiffe://devworkspace.local/ns/ops-crew/sa/unknown-worker")
    assert bad_sa.valid is False and bad_sa.reason.startswith("unauthorized_service_account:")


def test_token_exchange_router_oauth_cimd_and_spiffe_endpoints() -> None:
    client = _make_client()
    secret = get_auth_settings().jwt_secret_key
    subject = issue_subject_token("user-500", ["mcp:read", "ops:read"], secret=secret)

    resp = client.post(
        "/oauth/token",
        json={
            "grant_type": TOKEN_EXCHANGE_GRANT_TYPE,
            "subject_token": subject,
            "actor_agent": "ops-agent-service",
            "resource": MCP_RESOURCE,
            "scope": "mcp:read",
            "ttl_seconds": 120,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "Bearer" and body["scope"] == "mcp:read" and body["resource"] == MCP_RESOURCE
    assert verify_delegated_token(body["access_token"], MCP_RESOURCE, "mcp:read", DEFAULT_ISSUER, secret)["sub"] == "user-500"

    bad_grant = client.post(
        "/oauth/token",
        json={"grant_type": "client_credentials", "subject_token": subject, "actor_agent": "ops-agent-service", "resource": MCP_RESOURCE, "scope": "mcp:read"},
    )
    assert bad_grant.status_code == 400

    escalated = client.post(
        "/oauth/token",
        json={"grant_type": TOKEN_EXCHANGE_GRANT_TYPE, "subject_token": subject, "actor_agent": "ops-agent-service", "resource": MCP_RESOURCE, "scope": "mcp:admin"},
    )
    assert escalated.status_code == 403

    cimd = client.get("/.well-known/oauth-client-metadata")
    assert cimd.status_code == 200
    cimd_data = cimd.json()
    assert TOKEN_EXCHANGE_GRANT_TYPE in cimd_data["grant_types"]
    assert cimd_data["resource_indicators_supported"] is True
    assert cimd_data["authorization_response_iss_parameter_supported"] is True

    spiffe_ok = client.post("/auth/spiffe/verify", json={"spiffe_id": "spiffe://devworkspace.local/ns/ops-crew/sa/mcp-server-service"})
    assert spiffe_ok.status_code == 200 and spiffe_ok.json()["valid"] is True

    spiffe_bad = client.post("/auth/spiffe/verify", json={"spiffe_id": "spiffe://evil.local/ns/ops-crew/sa/mcp-server-service"})
    assert spiffe_bad.status_code == 200 and spiffe_bad.json()["valid"] is False


def test_owasp_agentic_2026_full_10_of_10_audit() -> None:
    report = run_owasp_agentic_audit()
    assert report.total_checks == 10
    assert report.passed_checks == 10
    assert report.failed_checks == 0
    assert report.all_passed is True
    assert report.pass_rate == 1.0
    assert [r.code for r in report.results] == [f"ASI{i:02d}" for i in range(1, 11)]

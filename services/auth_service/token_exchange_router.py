"""RFC 8693 Token Exchange, MCP 2026 CIMD Metadata & SPIFFE Verification Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from services.auth_service.config import get_auth_settings
from shared.token_exchange import (
    ACCESS_TOKEN_TYPE,
    DEFAULT_ISSUER,
    DEFAULT_TRUST_DOMAIN,
    MAX_DELEGATED_TTL_SECONDS,
    TOKEN_EXCHANGE_GRANT_TYPE,
    SpiffeVerificationResult,
    exchange_delegated_token,
    verify_spiffe_id,
)

router = APIRouter(tags=["agent-identity"])


class TokenExchangeRequest(BaseModel):
    grant_type: str = Field(..., description="Must be urn:ietf:params:oauth:grant-type:token-exchange")
    subject_token: str = Field(..., min_length=10)
    subject_token_type: str = Field(default=ACCESS_TOKEN_TYPE)
    actor_agent: str = Field(..., min_length=2, description="Acting agent/workload identifier")
    resource: str = Field(..., min_length=3, description="RFC 8707 target resource URI")
    scope: str = Field(..., min_length=1, description="Space-delimited attenuated scopes")
    ttl_seconds: int = Field(default=MAX_DELEGATED_TTL_SECONDS, ge=1)


class TokenExchangeResponse(BaseModel):
    access_token: str
    issued_token_type: str = ACCESS_TOKEN_TYPE
    token_type: str = "Bearer"
    expires_in: int
    scope: str
    resource: str
    issuer: str


class SpiffeVerifyRequest(BaseModel):
    spiffe_id: str = Field(..., min_length=10)
    trust_domain: str = Field(default=DEFAULT_TRUST_DOMAIN)


@router.post("/oauth/token", response_model=TokenExchangeResponse)
def oauth_token_exchange(payload: TokenExchangeRequest) -> TokenExchangeResponse:
    """RFC 8693 OAuth 2.0 Token Exchange with RFC 8707 Resource Indicators & RFC 9207 Issuer."""
    if payload.grant_type != TOKEN_EXCHANGE_GRANT_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"unsupported_grant_type: expected '{TOKEN_EXCHANGE_GRANT_TYPE}'",
        )

    settings = get_auth_settings()
    try:
        exchanged = exchange_delegated_token(
            subject_token=payload.subject_token,
            actor_agent=payload.actor_agent,
            target_resource=payload.resource,
            requested_scopes=payload.scope,
            ttl_seconds=payload.ttl_seconds,
            issuer=DEFAULT_ISSUER,
            secret=settings.jwt_secret_key,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    normalized_scope = " ".join(sorted({s for s in payload.scope.split() if s}))
    return TokenExchangeResponse(
        access_token=exchanged,
        expires_in=payload.ttl_seconds,
        scope=normalized_scope,
        resource=payload.resource.strip(),
        issuer=DEFAULT_ISSUER,
    )


@router.get("/.well-known/oauth-client-metadata")
def get_oauth_client_metadata() -> dict[str, Any]:
    """MCP 2026 Client ID Metadata Document (CIMD) for agentic OAuth discovery."""
    return {
        "client_id": f"{DEFAULT_ISSUER}/.well-known/oauth-client-metadata",
        "client_name": "DevWorkspace Ops Crew Agentic Client",
        "client_uri": "https://devworkspace.local",
        "token_endpoint": f"{DEFAULT_ISSUER}/oauth/token",
        "jwks_uri": f"{DEFAULT_ISSUER}/.well-known/jwks.json",
        "grant_types": [TOKEN_EXCHANGE_GRANT_TYPE, "authorization_code"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "private_key_jwt",
        "scope": "mcp:read mcp:write ops:read ops:execute audit:read",
        "resource_indicators_supported": True,
        "authorization_response_iss_parameter_supported": True,
        "spiffe_trust_domain": DEFAULT_TRUST_DOMAIN,
        "max_delegated_ttl_seconds": MAX_DELEGATED_TTL_SECONDS,
    }


@router.post("/auth/spiffe/verify", response_model=SpiffeVerificationResult)
def spiffe_verify(payload: SpiffeVerifyRequest) -> SpiffeVerificationResult:
    """Validate a workload SPIFFE ID against the configured trust domain and allowlist."""
    return verify_spiffe_id(payload.spiffe_id, trust_domain=payload.trust_domain)

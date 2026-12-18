"""RFC 8693 Token Exchange, RFC 8707 Resource Indicators, RFC 9207 Issuer Validation & SPIFFE."""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pydantic import BaseModel

TOKEN_EXCHANGE_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"
DEFAULT_ISSUER = "https://auth.devworkspace.local"
DEFAULT_TRUST_DOMAIN = "devworkspace.local"
DEFAULT_ALGORITHM = "HS256"
MAX_DELEGATED_TTL_SECONDS = 300

_SPIFFE_RE = re.compile(
    r"^spiffe://(?P<trust_domain>[a-z0-9.-]+)/ns/(?P<namespace>[a-z0-9-]+)/sa/(?P<service_account>[a-z0-9-]+)$"
)
DEFAULT_ALLOWED_SPIFFE_SERVICES: frozenset[str] = frozenset({
    "api-gateway", "auth-service", "ops-agent-service", "mcp-server-service",
    "hitl-service", "rag-service", "audit-service", "voice-service", "notification-service",
})
DEFAULT_ALLOWED_SPIFFE_NAMESPACES: frozenset[str] = frozenset({"ops-crew", "default", "prod"})


class SpiffeVerificationResult(BaseModel):
    valid: bool
    spiffe_id: str
    trust_domain: str
    namespace: str | None = None
    service_account: str | None = None
    reason: str = "ok"


def _resolve_secret(secret: str | None) -> str:
    return secret or os.getenv("JWT_SECRET_KEY", "dev-insecure-change-in-production")


def _normalize_scopes(scopes: str | Sequence[str]) -> set[str]:
    if isinstance(scopes, str):
        return {s for s in scopes.split() if s}
    return {str(s).strip() for s in scopes if str(s).strip()}


def issue_subject_token(
    sub: str,
    scopes: str | Sequence[str],
    *,
    issuer: str = DEFAULT_ISSUER,
    secret: str | None = None,
    ttl_seconds: int = 3600,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Mint a signed subject JWT for offline workflows and RFC 8693 exchange."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": sub,
        "iss": issuer,
        "scope": " ".join(sorted(_normalize_scopes(scopes))),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    if extra_claims:
        for key, value in extra_claims.items():
            payload.setdefault(key, value)
    return jwt.encode(payload, _resolve_secret(secret), algorithm=DEFAULT_ALGORITHM)


def exchange_delegated_token(
    subject_token: str,
    actor_agent: str,
    target_resource: str,
    requested_scopes: str | Sequence[str],
    ttl_seconds: int = MAX_DELEGATED_TTL_SECONDS,
    issuer: str = DEFAULT_ISSUER,
    secret: str | None = None,
) -> str:
    """RFC 8693 Token Exchange with strict scope attenuation, TTL cap, and RFC 8707 binding."""
    if not actor_agent or not actor_agent.strip():
        raise ValueError("actor_agent must be a non-empty identifier")
    if not target_resource or not target_resource.strip():
        raise ValueError("target_resource (RFC 8707) must be a non-empty URI")
    if ttl_seconds <= 0 or ttl_seconds > MAX_DELEGATED_TTL_SECONDS:
        raise PermissionError(f"Delegated token TTL must be 1..{MAX_DELEGATED_TTL_SECONDS}s (got {ttl_seconds}s)")

    signing_key = _resolve_secret(secret)
    try:
        subject_claims: dict[str, Any] = jwt.decode(
            subject_token, signing_key, algorithms=[DEFAULT_ALGORITHM], options={"verify_aud": False}
        )
    except jwt.PyJWTError as exc:
        raise PermissionError(f"Invalid or expired subject_token: {exc}") from exc

    subject_scopes = _normalize_scopes(subject_claims.get("scope", ""))
    req_scopes = _normalize_scopes(requested_scopes)
    if not req_scopes:
        raise PermissionError("requested_scopes must contain at least one scope")
    if not req_scopes.issubset(subject_scopes):
        raise PermissionError(f"Scope escalation denied: {sorted(req_scopes - subject_scopes)}")

    actor_chain: dict[str, Any] = {"sub": actor_agent.strip()}
    if isinstance(subject_claims.get("act"), dict):
        actor_chain["act"] = subject_claims["act"]

    now = datetime.now(UTC)
    resource_uri = target_resource.strip()
    delegated: dict[str, Any] = {
        "sub": subject_claims["sub"],
        "act": actor_chain,
        "aud": resource_uri,
        "resource": resource_uri,
        "scope": " ".join(sorted(req_scopes)),
        "iss": issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    for passthrough in ("tenant_id", "role"):
        if passthrough in subject_claims:
            delegated[passthrough] = subject_claims[passthrough]
    return jwt.encode(delegated, signing_key, algorithm=DEFAULT_ALGORITHM)


def verify_delegated_token(
    token: str,
    expected_resource: str,
    required_scope: str | Sequence[str],
    expected_issuer: str = DEFAULT_ISSUER,
    secret: str | None = None,
) -> dict[str, Any]:
    """Verify delegated JWT signature, expiry, RFC 9207 issuer, RFC 8707 resource, and scope."""
    try:
        claims: dict[str, Any] = jwt.decode(
            token, _resolve_secret(secret), algorithms=[DEFAULT_ALGORITHM], options={"verify_aud": False}
        )
    except jwt.PyJWTError as exc:
        raise PermissionError(f"Invalid or expired delegated token: {exc}") from exc

    if claims.get("iss") != expected_issuer:
        raise PermissionError(f"RFC 9207 issuer mismatch: expected '{expected_issuer}', got '{claims.get('iss')}'")
    if claims.get("resource") != expected_resource or claims.get("aud") != expected_resource:
        raise PermissionError(f"RFC 8707 resource mismatch: expected '{expected_resource}', got '{claims.get('resource')}'")

    granted = _normalize_scopes(claims.get("scope", ""))
    needed = _normalize_scopes(required_scope)
    if not needed.issubset(granted):
        raise PermissionError(f"Missing required scope(s): {sorted(needed - granted)}")
    return claims


def verify_spiffe_id(
    spiffe_id: str,
    trust_domain: str = DEFAULT_TRUST_DOMAIN,
    *,
    allowed_services: Iterable[str] = DEFAULT_ALLOWED_SPIFFE_SERVICES,
    allowed_namespaces: Iterable[str] = DEFAULT_ALLOWED_SPIFFE_NAMESPACES,
) -> SpiffeVerificationResult:
    """Validate SPIFFE workload identity `spiffe://<trust_domain>/ns/<ns>/sa/<service>`."""
    candidate = (spiffe_id or "").strip()
    match = _SPIFFE_RE.match(candidate)
    if not match:
        return SpiffeVerificationResult(valid=False, spiffe_id=candidate, trust_domain=trust_domain, reason="invalid_spiffe_format")

    dom, ns, sa = match.group("trust_domain"), match.group("namespace"), match.group("service_account")
    if dom != trust_domain:
        return SpiffeVerificationResult(valid=False, spiffe_id=candidate, trust_domain=dom, namespace=ns, service_account=sa, reason=f"untrusted_domain:{dom}")
    if ns not in set(allowed_namespaces):
        return SpiffeVerificationResult(valid=False, spiffe_id=candidate, trust_domain=dom, namespace=ns, service_account=sa, reason=f"unauthorized_namespace:{ns}")
    if sa not in set(allowed_services):
        return SpiffeVerificationResult(valid=False, spiffe_id=candidate, trust_domain=dom, namespace=ns, service_account=sa, reason=f"unauthorized_service_account:{sa}")
    return SpiffeVerificationResult(valid=True, spiffe_id=candidate, trust_domain=dom, namespace=ns, service_account=sa, reason="ok")

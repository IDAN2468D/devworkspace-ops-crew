"""Outbound A2A Client Mesh: strict allowlist, JWS card verification, RFC 8693 delegation & untrusted wrapping."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlparse

import httpx
import jwt

from services.ops_agent_service.guardrails import AgentGuardrails
from shared.schemas_phase17 import RemoteA2AAgentCard
from shared.token_exchange import (
    DEFAULT_ISSUER,
    DEFAULT_TRUST_DOMAIN,
    exchange_delegated_token,
)


def parse_allowed_peers(raw: str | None) -> dict[str, str]:
    """Parse A2A_ALLOWED_PEERS env var (JSON object or comma-separated name=url/url entries)."""
    text = (raw or "").strip()
    if not text:
        return {}
    if text.startswith("{"):
        parsed = json.loads(text)
        return {str(k).strip().lower(): str(v).strip().rstrip("/") for k, v in parsed.items() if str(v).strip()}
    peers: dict[str, str] = {}
    for item in text.split(","):
        cleaned = item.strip()
        if not cleaned:
            continue
        if "=" in cleaned:
            name, url = cleaned.split("=", 1)
            peers[name.strip().lower()] = url.strip().rstrip("/")
        else:
            parsed = urlparse(cleaned)
            host = (parsed.hostname or cleaned).lower()
            peers[host] = cleaned.rstrip("/")
    return peers


class A2AClientMesh:
    """Discovers allowlisted remote A2A peers, verifies JWS cards, delegates via RFC 8693, wraps replies."""

    def __init__(
        self,
        *,
        allowed_peers: dict[str, str] | str | None = None,
        card_jws_secret: str | None = None,
        token_secret: str | None = None,
        issuer: str = DEFAULT_ISSUER,
        trust_domain: str = DEFAULT_TRUST_DOMAIN,
        guardrails: AgentGuardrails | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        raw_peers = allowed_peers if allowed_peers is not None else os.getenv("A2A_ALLOWED_PEERS", "")
        self.allowed_peers: dict[str, str] = (
            {k.strip().lower(): v.strip().rstrip("/") for k, v in raw_peers.items()}
            if isinstance(raw_peers, dict)
            else parse_allowed_peers(raw_peers)
        )
        self._card_secret = card_jws_secret or os.getenv("A2A_CARD_SIGNING_KEY") or os.getenv("JWT_SECRET_KEY") or "dev-a2a-card-secret-change-me-32b"
        self._token_secret = token_secret or os.getenv("JWT_SECRET_KEY") or "dev-insecure-change-in-production"
        self.issuer = issuer
        self.trust_domain = trust_domain
        self.guardrails = guardrails or AgentGuardrails()
        self._client = client
        self.timeout_seconds = timeout_seconds
        self._cards: dict[str, RemoteA2AAgentCard] = {}

    def _resolve_allowlisted(self, peer_or_url: str) -> tuple[str, str]:
        target = (peer_or_url or "").strip().rstrip("/")
        key = target.lower()
        if key in self.allowed_peers:
            return key, self.allowed_peers[key]
        for name, base_url in self.allowed_peers.items():
            if base_url.lower() == key or urlparse(base_url).netloc.lower() == urlparse(target).netloc.lower() and urlparse(target).netloc:
                return name, base_url
        raise PermissionError(f"A2A peer '{peer_or_url}' is NOT in A2A_ALLOWED_PEERS allowlist.")

    def _verify_card_jws(self, body: dict[str, Any], header_jws: str, expected_url: str) -> dict[str, Any]:
        token = str(header_jws or body.get("jws_signature") or "").strip()
        if not token:
            raise PermissionError(f"A2A agent card from '{expected_url}' is missing JWS signature.")
        try:
            claims: dict[str, Any] = jwt.decode(token, self._card_secret, algorithms=["HS256"], options={"verify_aud": False})
        except jwt.PyJWTError as exc:
            raise PermissionError(f"Invalid A2A agent card JWS signature: {exc}") from exc
        if claims.get("base_url") and str(claims["base_url"]).rstrip("/") != expected_url.rstrip("/"):
            raise PermissionError("A2A agent card JWS base_url mismatch.")
        return claims

    async def discover_peer(self, peer_or_url: str) -> RemoteA2AAgentCard:
        """Fetch and JWS-verify /.well-known/agent-card.json for an allowlisted peer."""
        peer_name, base_url = self._resolve_allowlisted(peer_or_url)
        card_url = f"{base_url}/.well-known/agent-card.json"
        client = self._client or httpx.AsyncClient(timeout=self.timeout_seconds)
        should_close = self._client is None
        try:
            resp = await client.get(card_url)
            resp.raise_for_status()
            body = resp.json()
        finally:
            if should_close:
                await client.aclose()

        claims = self._verify_card_jws(body, resp.headers.get("x-agent-card-jws", ""), base_url)
        caps = [str(c) for c in (body.get("capabilities") or claims.get("capabilities") or [])]
        card = RemoteA2AAgentCard(
            peer_name=str(body.get("name") or peer_name),
            base_url=base_url,
            card_url=card_url,
            capabilities=caps,
            jws_verified=True,
            trust_domain=str(body.get("trust_domain") or claims.get("trust_domain") or self.trust_domain),
        )
        self._cards[peer_name] = card
        return card

    async def delegate_task(
        self,
        peer_or_url: str,
        *,
        subject_token: str,
        actor_agent: str,
        task_prompt: str,
        requested_scopes: str | Sequence[str],
        ttl_seconds: int = 120,
    ) -> dict[str, Any]:
        """Delegate a task with RFC 8693 attenuated token and wrap external output in <untrusted_data>."""
        peer_name, base_url = self._resolve_allowlisted(peer_or_url)
        card = self._cards.get(peer_name) or await self.discover_peer(peer_name)
        if not card.jws_verified:
            raise PermissionError(f"A2A peer '{peer_name}' card is not JWS-verified.")

        target_endpoint = f"{base_url}/api/v1/a2a/tasks"
        delegated_jwt = exchange_delegated_token(
            subject_token=subject_token,
            actor_agent=actor_agent,
            target_resource=target_endpoint,
            requested_scopes=requested_scopes,
            ttl_seconds=ttl_seconds,
            issuer=self.issuer,
            secret=self._token_secret,
        )

        client = self._client or httpx.AsyncClient(timeout=self.timeout_seconds)
        should_close = self._client is None
        try:
            resp = await client.post(
                target_endpoint,
                json={"prompt": task_prompt, "actor_agent": actor_agent},
                headers={"Authorization": f"Bearer {delegated_jwt}", "Content-Type": "application/json"},
            )
            resp.raise_for_status()
            raw_body = resp.json()
        finally:
            if should_close:
                await client.aclose()

        raw_text = str(raw_body.get("output") or raw_body.get("message") or json.dumps(raw_body, ensure_ascii=False))
        guard_dec = self.guardrails.check_untrusted_data(raw_text, source=f"a2a:{card.peer_name}")
        return {
            "ok": guard_dec.allowed,
            "peer": card.peer_name,
            "endpoint": target_endpoint,
            "guardrail_reason": guard_dec.reason,
            "wrapped_response": guard_dec.sanitized_text,
            "blocked": not guard_dec.allowed,
        }

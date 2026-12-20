"""Tamper-evident SHA-256 hash-chained & JWS-signed audit ledger for HIGH/CRITICAL HITL events."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import jwt
from fastapi import APIRouter, Header, Query

from shared.events_topics import TOPIC_AUDIT_RECEIPT_SIGNED
from shared.schemas_phase17 import SignedAuditReceipt

GENESIS_HASH = "0" * 64
SIGNABLE_EVENTS = frozenset({"hitl.action.decided", "hitl.action.undone"})
SIGNABLE_RISKS = frozenset({"HIGH", "CRITICAL"})


def _canonical_json(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def compute_payload_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def compute_chain_hash(prev_hash: str, payload_hash: str) -> str:
    return hashlib.sha256(f"{prev_hash}:{payload_hash}".encode()).hexdigest()


def should_sign_hitl_event(event_type: str, payload: dict[str, Any]) -> bool:
    """Return True only for HIGH/CRITICAL HITL decisions or rollbacks."""
    risk = str((payload or {}).get("risk_level") or "").strip().upper()
    return event_type in SIGNABLE_EVENTS and risk in SIGNABLE_RISKS


class AuditLedgerSigner:
    """Maintains per-tenant SHA-256 hash chains and compact JWS signatures."""

    def __init__(self, *, signing_key: str | None = None, algorithm: str = "HS256") -> None:
        self._key = signing_key or os.getenv("AUDIT_LEDGER_SIGNING_KEY") or os.getenv("JWT_SECRET_KEY") or "dev-ledger-signing-key-change-me-32b"
        self.algorithm = algorithm
        self._chains: dict[str, list[tuple[SignedAuditReceipt, dict[str, Any]]]] = {}

    def clear(self) -> None:
        self._chains.clear()

    def _sign_jws(self, receipt_claims: dict[str, Any]) -> str:
        return jwt.encode(receipt_claims, self._key, algorithm=self.algorithm)

    def _verify_jws(self, token: str, expected_chain_hash: str, expected_action_id: str) -> bool:
        try:
            claims = jwt.decode(token, self._key, algorithms=[self.algorithm])
            return claims.get("chain_hash") == expected_chain_hash and claims.get("action_id") == expected_action_id
        except jwt.PyJWTError:
            return False

    def append_receipt(self, tenant_id: str, action_id: str, payload: dict[str, Any]) -> SignedAuditReceipt:
        """Hash-chain and JWS-sign a HIGH/CRITICAL HITL decision or undo event."""
        tid = (tenant_id or "default").strip() or "default"
        chain = self._chains.setdefault(tid, [])
        prev_hash = chain[-1][0].chain_hash if chain else GENESIS_HASH
        payload_copy = json.loads(_canonical_json(payload or {}))
        payload_hash = compute_payload_hash(payload_copy)
        chain_hash = compute_chain_hash(prev_hash, payload_hash)
        receipt_id = f"rcpt_{uuid4().hex[:14]}"
        signed_at = datetime.now(UTC)
        jws_sig = self._sign_jws({
            "receipt_id": receipt_id,
            "tenant_id": tid,
            "action_id": action_id,
            "prev_hash": prev_hash,
            "payload_hash": payload_hash,
            "chain_hash": chain_hash,
            "iat": int(signed_at.timestamp()),
        })
        receipt = SignedAuditReceipt(
            receipt_id=receipt_id,
            action_id=action_id,
            prev_hash=prev_hash,
            payload_hash=payload_hash,
            chain_hash=chain_hash,
            jws_signature=jws_sig,
            signed_at=signed_at,
        )
        chain.append((receipt, payload_copy))
        return receipt

    def get_receipts(self, tenant_id: str) -> list[SignedAuditReceipt]:
        tid = (tenant_id or "default").strip() or "default"
        return [rcpt for rcpt, _ in self._chains.get(tid, [])]

    def verify_chain(self, tenant_id: str) -> dict[str, Any]:
        """Verify full chain continuity, payload hashes, and JWS signatures for a tenant."""
        tid = (tenant_id or "default").strip() or "default"
        entries = self._chains.get(tid, [])
        expected_prev = GENESIS_HASH
        for idx, (receipt, payload) in enumerate(entries):
            if receipt.prev_hash != expected_prev:
                return {"valid": False, "tenant_id": tid, "length": len(entries), "broken_at_index": idx, "reason": "prev_hash_mismatch"}
            actual_payload_hash = compute_payload_hash(payload)
            if actual_payload_hash != receipt.payload_hash:
                return {"valid": False, "tenant_id": tid, "length": len(entries), "broken_at_index": idx, "reason": "payload_hash_mismatch"}
            expected_chain = compute_chain_hash(expected_prev, receipt.payload_hash)
            if expected_chain != receipt.chain_hash:
                return {"valid": False, "tenant_id": tid, "length": len(entries), "broken_at_index": idx, "reason": "chain_hash_mismatch"}
            if not self._verify_jws(receipt.jws_signature, receipt.chain_hash, receipt.action_id):
                return {"valid": False, "tenant_id": tid, "length": len(entries), "broken_at_index": idx, "reason": "jws_invalid"}
            expected_prev = receipt.chain_hash
        return {"valid": True, "tenant_id": tid, "length": len(entries), "broken_at_index": None, "reason": "ok"}


async def maybe_sign_and_publish(
    signer: AuditLedgerSigner,
    event_bus: Any,
    event_type: str,
    tenant_id: str,
    payload: dict[str, Any],
) -> SignedAuditReceipt | None:
    """Sign qualifying HIGH/CRITICAL HITL events and publish audit.receipt.signed."""
    if not should_sign_hitl_event(event_type, payload):
        return None
    action_id = str(payload.get("action_id") or payload.get("id") or f"act_{uuid4().hex[:8]}")
    receipt = signer.append_receipt(tenant_id, action_id, payload)
    if event_bus is not None and hasattr(event_bus, "publish"):
        await event_bus.publish(TOPIC_AUDIT_RECEIPT_SIGNED, TOPIC_AUDIT_RECEIPT_SIGNED, receipt.model_dump(mode="json"))
    return receipt


def create_ledger_router(signer_getter: Callable[[], AuditLedgerSigner]) -> APIRouter:
    """Expose GET /audit/verify-chain (and /api/v1/audit/verify-chain)."""
    router = APIRouter(tags=["audit-ledger"])

    @router.get("/audit/verify-chain")
    @router.get("/api/v1/audit/verify-chain")
    async def verify_audit_chain(
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
        tenant_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        resolved = (x_tenant_id or tenant_id or "default").strip() or "default"
        return signer_getter().verify_chain(resolved)

    return router

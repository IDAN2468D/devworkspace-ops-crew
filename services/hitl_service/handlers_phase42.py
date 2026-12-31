"""Phase 42 HITL v2 handlers for IL Gov & Bills Ops (`il_bills_save_record`, `il_bills_send_appeal`)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.ledger_signer import AuditLedgerSigner
from shared import schemas_phase42_il_bills as s
from shared.il_bills_guard import (
    is_forbidden_payment,
    sanitize_and_redact_il_bill,
    wrap_untrusted_il_bill,
)

EXECUTED_PHASE42_ACTIONS: list[dict[str, Any]] = []
MAX_EXECUTED_PHASE42_ACTIONS = 1000
_PHASE42_LEDGER_SIGNER = AuditLedgerSigner()
_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
NON_LEGAL_ADVICE_NOTICE = "הבהרה: מסמך זה אינו מהווה ייעוץ משפטי ואינו מחליף התייעצות עם עורך דין מוסמך."


def get_phase42_ledger_signer() -> AuditLedgerSigner:
    """Return the AuditLedgerSigner used to sign Phase 42 IL Bills HITL receipts."""
    return _PHASE42_LEDGER_SIGNER


def _norm_role(payload: dict[str, Any]) -> str:
    return str(payload.get("_auth_role") or payload.get("role") or payload.get("user_role") or payload.get("requested_by_role") or "viewer").strip().lower()


def _tenant_id(payload: dict[str, Any]) -> str:
    return str(payload.get("tenant_id") or "default").strip() or "default"


def _assert_not_payment(action_type: str, payload: dict[str, Any]) -> None:
    if is_forbidden_payment(action_type, payload):
        raise HTTPException(status_code=403, detail=f"{s.IL_BILL_PAYMENT_FORBIDDEN}: automatic payment action '{action_type}' is strictly forbidden.")


def _check_doc_bytes(text: str, field_name: str) -> None:
    if len(text.encode("utf-8")) > s.MAX_DOC_BYTES:
        raise HTTPException(status_code=413, detail=f"{s.IL_BILL_DOC_TOO_LARGE}: {field_name} exceeds {s.MAX_DOC_BYTES} bytes.")


def _redact_field(value: Any, masked: list[str]) -> str:
    safe, found = sanitize_and_redact_il_bill(str(value or "").strip())
    for tag in found:
        if tag not in masked:
            masked.append(tag)
    return safe


def _require_preview(payload: dict[str, Any], action_type: str, masked: list[str]) -> str:
    preview = payload.get("dry_run_preview")
    if not preview or (isinstance(preview, str) and not preview.strip()):
        raise HTTPException(status_code=400, detail=f"{action_type} requires dry_run_preview.")
    raw = preview.strip() if isinstance(preview, str) else str(preview.get("summary_line") or preview)
    return _redact_field(raw, masked)


def _with_disclaimer(text: str) -> str:
    return text if NON_LEGAL_ADVICE_NOTICE in text else f"{text}\n\n{NON_LEGAL_ADVICE_NOTICE}".strip()


def _redact_metadata(payload: dict[str, Any], masked: list[str]) -> dict[str, Any]:
    return {
        "bill_id": _redact_field(payload.get("bill_id"), masked),
        "provider": _redact_field(payload.get("provider"), masked),
        "category": _redact_field(payload.get("category") or "other", masked),
        "due_date": _redact_field(payload.get("due_date"), masked) if payload.get("due_date") else None,
        "reference_number": _redact_field(payload.get("reference_number"), masked),
    }


def _sign_and_record(action_type: str, tid: str, risk: str, ttl: int, receipt_fields: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    ref_id = f"p42_{uuid4().hex[:10]}"
    receipt = _PHASE42_LEDGER_SIGNER.append_receipt(tid, ref_id, {"action_id": ref_id, "action_type": action_type, "risk_level": risk, "tenant_id": tid, **receipt_fields})
    entry: dict[str, Any] = {
        "mode": "dry_run", "action_type": action_type, "execution_ref": ref_id, "tenant_id": tid, **extra,
        "risk_level": risk, "allow_auto_approve": False, "ttl_seconds": ttl, "executed_write": False,
        "ledger_sign_required": True, "ledger_signature": receipt.jws_signature,
        "ledger_receipt": receipt.model_dump(mode="json"), "executed_at": datetime.now(UTC).isoformat(),
    }
    EXECUTED_PHASE42_ACTIONS.append(entry)
    if len(EXECUTED_PHASE42_ACTIONS) > MAX_EXECUTED_PHASE42_ACTIONS:
        del EXECUTED_PHASE42_ACTIONS[:-MAX_EXECUTED_PHASE42_ACTIONS]
    return entry


def build_phase42_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate mandatory PII-redacted dry-run preview for Phase 42 IL Bills HITL actions."""
    _assert_not_payment(action_type, payload)
    tid, masked = _tenant_id(payload), []
    raw_bill_id, raw_provider = str(payload.get("bill_id") or "").strip(), str(payload.get("provider") or "").strip()
    meta = _redact_metadata(payload, masked)
    bill_id, provider = meta["bill_id"], meta["provider"]
    if action_type == s.IL_BILLS_SAVE_ACTION:
        raw_text = str(payload.get("doc_text") or payload.get("notes") or "")
        _check_doc_bytes(raw_text, "doc_text")
        safe_text = _redact_field(raw_text, masked)
        allowed = bool(raw_bill_id or raw_provider)
        return {
            "kind": "phase42_il_bills_save_record", "action_type": action_type, "tenant_id": tid, "bill_id": bill_id,
            "provider": provider, "due_date": meta["due_date"], "reference_number": meta["reference_number"],
            "sanitized_notes": safe_text, "untrusted_data": wrap_untrusted_il_bill(raw_text), "masked_entities": masked,
            "guard_allowed": allowed, "guard_reason": "ok" if allowed else "missing_bill_id_or_provider",
            "risk_level": "MEDIUM", "allow_auto_approve": False, "ttl_seconds": 900, "executed_write": False, "ledger_sign_required": True,
            "summary_line": f"[IL Bills Save MEDIUM] tenant='{tid}' provider='{provider}' bill='{bill_id}' (ttl=900s, allow_auto_approve=False)",
        }
    raw_appeal = str(payload.get("appeal_draft") or payload.get("appeal_letter") or payload.get("appeal_reason") or payload.get("doc_text") or "")
    _check_doc_bytes(raw_appeal, "doc_text")
    safe_appeal = _redact_field(raw_appeal, masked)
    allowed = bool(raw_appeal.strip())
    return {
        "kind": "phase42_il_bills_send_appeal", "action_type": action_type, "tenant_id": tid, "bill_id": bill_id,
        "provider": provider, "due_date": meta["due_date"], "reference_number": meta["reference_number"],
        "sanitized_appeal": _with_disclaimer(safe_appeal), "untrusted_data": wrap_untrusted_il_bill(raw_appeal),
        "masked_entities": masked, "non_legal_advice_notice": NON_LEGAL_ADVICE_NOTICE, "guard_allowed": allowed,
        "guard_reason": "ok" if allowed else "missing_appeal_content", "risk_level": "CRITICAL",
        "allow_auto_approve": False, "ttl_seconds": 600, "executed_write": False, "ledger_sign_required": True,
        "summary_line": f"[IL Bills Send Appeal CRITICAL] tenant='{tid}' provider='{provider}' bill='{bill_id}' (ttl=600s, allow_auto_approve=False)",
    }


def execute_il_bills_save_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute MEDIUM-risk HITL bill record save (operator+, signed audit receipt)."""
    _assert_not_payment(s.IL_BILLS_SAVE_ACTION, payload)
    if _norm_role(payload) not in _WRITE_ROLES:
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.IL_BILLS_SAVE_ACTION} requires 'operator' or 'admin' role.")
    masked: list[str] = []
    preview = _require_preview(payload, s.IL_BILLS_SAVE_ACTION, masked)
    raw_bill_id, raw_provider = str(payload.get("bill_id") or "").strip(), str(payload.get("provider") or "").strip()
    if not (raw_bill_id or raw_provider):
        raise HTTPException(status_code=400, detail="bill_id or provider is required for il_bills_save_record.")
    raw_notes = str(payload.get("doc_text") or payload.get("notes") or "")
    _check_doc_bytes(raw_notes, "doc_text")
    meta = _redact_metadata(payload, masked)
    safe_notes = _redact_field(raw_notes, masked)
    fields = {
        **meta, "amount": payload.get("amount"), "currency": str(payload.get("currency") or "ILS"),
        "sanitized_notes": safe_notes, "untrusted_data": wrap_untrusted_il_bill(raw_notes), "masked_entities": masked,
    }
    return _sign_and_record(s.IL_BILLS_SAVE_ACTION, _tenant_id(payload), "MEDIUM", 900, {**fields, "dry_run_preview": preview}, fields)


def execute_il_bills_send_appeal(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute CRITICAL admin-only HITL appeal submission with AuditLedgerSigner receipt."""
    _assert_not_payment(s.IL_BILLS_SEND_APPEAL_ACTION, payload)
    if _norm_role(payload) != "admin":
        raise HTTPException(status_code=403, detail=f"{s.FORBIDDEN}: {s.IL_BILLS_SEND_APPEAL_ACTION} requires 'admin' role.")
    masked: list[str] = []
    preview = _require_preview(payload, s.IL_BILLS_SEND_APPEAL_ACTION, masked)
    raw_appeal = str(payload.get("appeal_draft") or payload.get("appeal_letter") or payload.get("appeal_reason") or payload.get("doc_text") or "").strip()
    if not raw_appeal:
        raise HTTPException(status_code=400, detail="appeal_draft or appeal_reason is required for il_bills_send_appeal.")
    _check_doc_bytes(raw_appeal, "doc_text")
    meta = _redact_metadata(payload, masked)
    safe_appeal = _redact_field(raw_appeal, masked)
    fields = {
        "bill_id": meta["bill_id"], "provider": meta["provider"], "due_date": meta["due_date"],
        "reference_number": meta["reference_number"], "sanitized_appeal": _with_disclaimer(safe_appeal),
        "untrusted_data": wrap_untrusted_il_bill(raw_appeal), "masked_entities": masked,
        "non_legal_advice_notice": NON_LEGAL_ADVICE_NOTICE, "disclaimer": NON_LEGAL_ADVICE_NOTICE,
    }
    return _sign_and_record(s.IL_BILLS_SEND_APPEAL_ACTION, _tenant_id(payload), "CRITICAL", 600, {**fields, "dry_run_preview": preview}, fields)


PHASE42_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {s.IL_BILLS_SAVE_ACTION: execute_il_bills_save_record, s.IL_BILLS_SEND_APPEAL_ACTION: execute_il_bills_send_appeal}
__all__ = ["EXECUTED_PHASE42_ACTIONS", "MAX_EXECUTED_PHASE42_ACTIONS", "NON_LEGAL_ADVICE_NOTICE", "PHASE42_HANDLERS", "build_phase42_dry_run_preview", "execute_il_bills_save_record", "execute_il_bills_send_appeal", "get_phase42_ledger_signer"]

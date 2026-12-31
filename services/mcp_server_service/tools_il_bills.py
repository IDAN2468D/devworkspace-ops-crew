"""Phase 42 MCP Tool #88: il_gov_bills_ops (local SQLite, hard payment block, HITL v2)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from services.audit_service.ledger_signer import AuditLedgerSigner
from services.mcp_server_service.il_bills_analyzer import (
    IlBillsStore,
    detect_anomalies,
    draft_appeal_letter,
    list_renewals,
)
from services.mcp_server_service.il_bills_parser import parse_il_bill
from shared.il_bills_guard import is_forbidden_payment, sanitize_and_redact_il_bill
from shared.schemas_phase42_il_bills import (
    FORBIDDEN,
    IL_BILL_INVALID_INPUT,
    IL_BILL_PAYMENT_FORBIDDEN,
    IL_BILLS_SAVE_ACTION,
    IL_BILLS_SEND_APPEAL_ACTION,
    IlBillCategory,
    IlBillsError,
    IlBillsResult,
)

IL_BILLS_READ_ACTIONS: frozenset[str] = frozenset({"summary", "parse", "anomalies", "renewals", "appeal"})
IL_BILLS_WRITE_ACTIONS: frozenset[str] = frozenset({"save", "send"})
IL_BILLS_ALLOWED_ACTIONS: frozenset[str] = IL_BILLS_READ_ACTIONS | IL_BILLS_WRITE_ACTIONS | frozenset({"pay", "auto_pay"})
IL_BILLS_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})
IL_BILLS_ADMIN_ROLES: frozenset[str] = frozenset({"admin"})
PHASE42_STRICT_TENANT_TOOLS: frozenset[str] = frozenset({"il_gov_bills_ops"})
MAX_IL_BILLS_PROPOSALS = 1000
IL_BILLS_HITL_PROPOSALS: list[dict[str, Any]] = []

_DEFAULT_STORE = IlBillsStore()
_BILLS_LEDGER_SIGNER = AuditLedgerSigner()


def _norm_tenant(tenant_id: str | None) -> str: return (tenant_id or "default").strip() or "default"
def get_il_bills_store() -> IlBillsStore: return _DEFAULT_STORE
def get_il_bills_ledger_signer() -> AuditLedgerSigner: return _BILLS_LEDGER_SIGNER
def reset_il_bills_store() -> None:
    _DEFAULT_STORE.reset()
    IL_BILLS_HITL_PROPOSALS.clear()


def _sanitize_records(records: list[dict[str, Any]], tid: str) -> list[dict[str, Any]]:
    clean_rows: list[dict[str, Any]] = []
    for raw in records:
        if not isinstance(raw, dict):
            continue
        row_tid = str(raw.get("tenant_id") or "").strip()
        if row_tid and row_tid != tid:
            continue
        row = dict(raw)
        row["tenant_id"] = tid
        for field in ("bill_id", "provider", "category", "currency", "due_date", "reference_number", "period", "status", "untrusted_data"):
            if row.get(field) is not None:
                row[field] = sanitize_and_redact_il_bill(str(row[field]))[0]
        clean_rows.append(row)
    return clean_rows


def _err(status_code: int, code: str, message: str, *, action: str, tenant_id: str) -> dict[str, Any]:
    return IlBillsResult(ok=False, action=action, tenant_id=tenant_id, status_code=status_code, error_code=code, message=message, executed_write=False).model_dump(mode="json")


def _handle_read(
    act: str, tid: str, doc_text: str, bill_id: str, provider: str, category: str | IlBillCategory,
    amount: float | None, currency: str, due_date: str | None, reference_number: str,
    historical_amounts: list[float], records: list[dict[str, Any]], appeal_reason: str, store: IlBillsStore,
) -> dict[str, Any]:
    if act == "parse":
        parsed = parse_il_bill(doc_text, tenant_id=tid, provider=provider, category=category, bill_id=bill_id)
        return IlBillsResult(ok=True, action=act, tenant_id=tid, parsed_bill=parsed, untrusted_data=parsed.untrusted_data, masked_entities=parsed.masked_entities).model_dump(mode="json")
    safe_records = _sanitize_records(records, tid) if records else []
    if act == "anomalies":
        found = detect_anomalies(
            records=safe_records or (None if amount is not None else store.list_records(tid)), amount=amount, provider=provider,
            category=category, historical_amounts=historical_amounts, bill_id=bill_id, currency=currency, due_date=due_date, reference_number=reference_number,
        )
        return IlBillsResult(
            ok=True, action=act, tenant_id=tid, anomalies=found,
            summary={"checked": len(found), "anomalies_count": sum(1 for a in found if a.is_anomaly), "duplicates_count": sum(1 for a in found if a.is_duplicate)},
        ).model_dump(mode="json")
    if act == "renewals":
        items = list_renewals(tenant_id=tid, store=store, records=safe_records or None)
        return IlBillsResult(ok=True, action=act, tenant_id=tid, renewals=items, summary={"total": len(items), "urgent_count": sum(1 for r in items if r.urgent)}).model_dump(mode="json")
    if act == "appeal":
        draft = draft_appeal_letter(bill_id=bill_id, provider=provider, category=category, amount=amount, currency=currency, due_date=due_date, reference_number=reference_number, appeal_reason=appeal_reason, doc_text=doc_text, tenant_id=tid)
        return IlBillsResult(ok=True, action=act, tenant_id=tid, appeal_draft=draft, masked_entities=list(draft.get("masked_entities") or []), message=str(draft.get("disclaimer") or "")).model_dump(mode="json")
    stored = safe_records or store.list_records(tid)
    anoms, renewals = (detect_anomalies(records=stored) if stored else []), list_renewals(tenant_id=tid, store=store)
    summary = {"tenant_id": tid, "total_records": len(stored), "anomalies_count": sum(1 for a in anoms if a.is_anomaly), "urgent_renewals_count": sum(1 for r in renewals if r.urgent), "total_renewals": len(renewals), "auto_payment_enabled": False}
    return IlBillsResult(ok=True, action="summary", tenant_id=tid, records=stored, anomalies=anoms, renewals=renewals, summary=summary).model_dump(mode="json")


def _handle_hitl_proposal(
    act: str, tid: str, role: str, bill_id: str, provider: str, category: str | IlBillCategory,
    amount: float | None, currency: str, due_date: str | None, reference_number: str, appeal_reason: str, doc_text: str,
) -> dict[str, Any]:
    if act == "save":
        if role not in IL_BILLS_WRITE_ROLES:
            return _err(403, FORBIDDEN, "save requires operator, developer, or admin role.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, ref_id = IL_BILLS_SAVE_ACTION, "MEDIUM", 900, f"billsave_{uuid4().hex[:10]}"
        masked: list[str] = []
        def _clean(val: Any) -> str:
            txt, tags = sanitize_and_redact_il_bill(str(val or ""))
            masked.extend(t for t in tags if t not in masked)
            return txt
        safe_bid, safe_prov = _clean(bill_id), _clean(provider)
        safe_cat = _clean(category.value if isinstance(category, IlBillCategory) else category)
        safe_due = _clean(due_date) if due_date else None
        safe_ref, safe_cur = _clean(reference_number), _clean(currency or "ILS")
        draft = None
        preview = {"summary": f"Save Israeli bill record '{safe_bid or safe_ref or 'new'}' for tenant '{tid}'", "tenant_id": tid, "bill_id": safe_bid, "provider": safe_prov, "category": safe_cat, "amount": amount, "currency": safe_cur, "due_date": safe_due, "reference_number": safe_ref}
    else:
        if role not in IL_BILLS_ADMIN_ROLES:
            return _err(403, FORBIDDEN, "send requires admin role.", action=act, tenant_id=tid)
        hitl_action, risk, ttl, ref_id = IL_BILLS_SEND_APPEAL_ACTION, "CRITICAL", 600, f"billsend_{uuid4().hex[:10]}"
        draft = draft_appeal_letter(bill_id=bill_id, provider=provider, category=category, amount=amount, currency=currency, due_date=due_date, reference_number=reference_number, appeal_reason=appeal_reason, doc_text=doc_text, tenant_id=tid)
        masked = list(draft.get("masked_entities") or [])
        preview = {"summary": f"Send formal Hebrew appeal for '{draft['bill_id']}' to '{draft['provider']}' (CRITICAL)", "tenant_id": tid, "bill_id": draft["bill_id"], "provider": draft["provider"], "reference_number": draft["reference_number"], "due_date": draft.get("due_date"), "category": draft.get("category"), "disclaimer": draft["disclaimer"]}
    receipt = _BILLS_LEDGER_SIGNER.append_receipt(tid, ref_id, {"action_id": ref_id, "action_type": hitl_action, "risk_level": risk, "ttl_seconds": ttl, "allow_auto_approve": False, "tenant_id": tid, "role": role, "dry_run_preview": preview})
    res = IlBillsResult(
        ok=True, action=act, tenant_id=tid, status_code=200, executed_write=False, risk_level=risk, allow_auto_approve=False,
        ttl_seconds=ttl, hitl_action_type=hitl_action, appeal_draft=draft, masked_entities=masked, dry_run_preview=preview,
        ledger_receipt=receipt.model_dump(mode="json"), message="pending_hitl",
    ).model_dump(mode="json")
    IL_BILLS_HITL_PROPOSALS.append(res)
    if len(IL_BILLS_HITL_PROPOSALS) > MAX_IL_BILLS_PROPOSALS:
        del IL_BILLS_HITL_PROPOSALS[:-MAX_IL_BILLS_PROPOSALS]
    return res


def il_gov_bills_ops(
    action: str = "summary", doc_text: str = "", bill_id: str = "", provider: str = "",
    category: str = "other", amount: float | None = None, currency: str = "ILS",
    due_date: str | None = None, reference_number: str = "", historical_amounts: list[float] | None = None,
    records: list[dict[str, Any]] | None = None, appeal_reason: str = "",
    tenant_id: str = "default", caller_role: str = "viewer", *, store: IlBillsStore | None = None, **extra: Any,
) -> dict[str, Any]:
    """MCP Tool #88: Free local Israeli bureaucracy, bills, renewals & appeals ops (zero auto-payment)."""
    act, tid, role = (action or "").strip().lower(), _norm_tenant(tenant_id), (caller_role or "viewer").strip().lower()
    if is_forbidden_payment(act, {"bill_id": bill_id, "provider": provider, "reference_number": reference_number, "appeal_reason": appeal_reason, **extra}):
        return _err(403, IL_BILL_PAYMENT_FORBIDDEN, "Automated bill payments are strictly forbidden by policy (403).", action=act, tenant_id=tid)
    if act not in IL_BILLS_ALLOWED_ACTIONS:
        return _err(400, IL_BILL_INVALID_INPUT, f"Unsupported action '{act}'.", action=act, tenant_id=tid)
    try:
        if act in IL_BILLS_READ_ACTIONS:
            return _handle_read(act, tid, doc_text, bill_id.strip(), provider.strip(), category, amount, currency, due_date, reference_number.strip(), historical_amounts or [], records or [], appeal_reason, store or _DEFAULT_STORE)
        return _handle_hitl_proposal(act, tid, role, bill_id.strip(), provider.strip(), category, amount, currency, due_date, reference_number.strip(), appeal_reason, doc_text)
    except IlBillsError as exc:
        return _err(exc.status_code, exc.code, str(exc), action=act, tenant_id=tid)


__all__ = ["IL_BILLS_ADMIN_ROLES", "IL_BILLS_ALLOWED_ACTIONS", "IL_BILLS_HITL_PROPOSALS", "IL_BILLS_READ_ACTIONS", "IL_BILLS_WRITE_ACTIONS", "IL_BILLS_WRITE_ROLES", "PHASE42_STRICT_TENANT_TOOLS", "get_il_bills_ledger_signer", "get_il_bills_store", "il_gov_bills_ops", "reset_il_bills_store"]

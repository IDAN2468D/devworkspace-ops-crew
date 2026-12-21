"""Deterministic parsers for receipts/invoices and contracts/tables (HE/EN)."""

from __future__ import annotations

import re
from typing import Any

from shared.schemas_phase20 import DocumentType, StructuredContract, StructuredReceipt

_AMOUNT_RE = re.compile(r"(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)")
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})\b")
_LINE_ITEM_QTY_RE = re.compile(
    r"^(?P<desc>.+?)\s+(?P<qty>\d+(?:\.\d+)?)\s*[x×*]\s*(?P<unit>\d+(?:\.\d{1,2})?)\s*=\s*(?P<total>\d+(?:\.\d{1,2})?)\s*(?:₪|ש\"ח|ILS|USD|\$|EUR|€)?$",
    re.I,
)
_CLAUSE_RE = re.compile(r"^(?:\d+[.)]|סעיף\s*\d+[:.)]?|Clause\s*\d+[:.)]?)\s*(.+)$", re.I)


def _to_float(raw: str) -> float:
    return round(float(raw.replace(",", "")), 2)


def _detect_currency(text: str) -> str:
    if any(tok in text for tok in ("₪", 'ש"ח', "ILS", "NIS")):
        return "ILS"
    if "$" in text or "USD" in text.upper():
        return "USD"
    if "€" in text or "EUR" in text.upper():
        return "EUR"
    return "ILS"


def detect_doc_type(text: str, filename: str = "", hint: DocumentType | None = None) -> DocumentType:
    """Infer document type from explicit hint, filename, and HE/EN text markers."""
    if hint is not None:
        return hint
    haystack = f"{filename}\n{text}".lower()
    if any(k in haystack for k in ("invoice", "חשבונית")):
        return "invoice"
    if any(k in haystack for k in ("receipt", "קבלה", "מע\"מ", "סה\"כ", "total")):
        return "receipt"
    if any(k in haystack for k in ("contract", "agreement", "חוזה", "הסכם", "סעיף", "clause")):
        return "contract"
    return "generic"


def parse_receipt(text: str) -> StructuredReceipt:
    """Extract vendor, date, total, currency, VAT, and line items from HE/EN text."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    vendor, date_str, total, vat_amount = "unknown", "", 0.0, 0.0
    line_items: list[dict[str, Any]] = []

    for ln in lines:
        if vendor == "unknown":
            m_vendor = re.match(r"^(?:ספק|חנות|בית עסק|vendor|merchant|store)\s*[:：]\s*(.+)$", ln, re.I)
            if m_vendor:
                vendor = m_vendor.group(1).strip()
        if not date_str:
            m_date = _DATE_RE.search(ln)
            if m_date:
                date_str = m_date.group(1)
        if re.search(r'(?:מע"מ|vat)', ln, re.I):
            amounts = _AMOUNT_RE.findall(ln)
            if amounts:
                vat_amount = _to_float(amounts[-1])
            continue
        if re.search(r'(?:סה"כ|סך הכל|total|amount due|grand total)', ln, re.I):
            amounts = _AMOUNT_RE.findall(ln)
            if amounts:
                total = _to_float(amounts[-1])
            continue
        m_item = _LINE_ITEM_QTY_RE.match(ln)
        if m_item:
            line_items.append({
                "description": m_item.group("desc").strip(),
                "quantity": float(m_item.group("qty")),
                "unit_price": _to_float(m_item.group("unit")),
                "total": _to_float(m_item.group("total")),
            })

    if vendor == "unknown" and lines:
        vendor = lines[0][:120]
    if total == 0.0 and line_items:
        total = round(sum(float(i["total"]) for i in line_items), 2)
    return StructuredReceipt(
        vendor=vendor,
        date=date_str,
        total=total,
        currency=_detect_currency(text),
        vat_amount=vat_amount,
        line_items=line_items,
    )


def parse_contract(text: str) -> StructuredContract:
    """Extract title, parties, effective date, numbered clauses, and pipe tables."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    title = lines[0][:160] if lines else ""
    parties: list[str] = []
    clauses: list[str] = []
    table_rows: list[list[str]] = []
    effective_date = ""

    for ln in lines:
        if not effective_date:
            m_date = _DATE_RE.search(ln)
            if m_date:
                effective_date = m_date.group(1)
        m_parties = re.match(r"^(?:בין|לבין|parties|between)\s*[:：]\s*(.+)$", ln, re.I)
        if m_parties:
            parts = re.split(r"\s+(?:לבין|and|בין)\s*[:：]?\s*", m_parties.group(1), flags=re.I)
            parties.extend(p.strip() for p in parts if p.strip())
            continue
        m_clause = _CLAUSE_RE.match(ln)
        if m_clause:
            clauses.append(m_clause.group(1).strip())
            continue
        if ln.startswith("|") and ln.endswith("|"):
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if cells and not all(re.fullmatch(r"[-:\s]+", c) for c in cells):
                table_rows.append(cells)

    tables: list[dict[str, Any]] = []
    if len(table_rows) >= 2:
        headers, rows = table_rows[0], table_rows[1:]
        tables.append({"headers": headers, "rows": rows})
    return StructuredContract(
        title=title,
        parties=parties,
        effective_date=effective_date,
        clauses=clauses,
        tables=tables,
    )


def parse_document(
    text: str,
    filename: str = "",
    hint: DocumentType | None = None,
) -> tuple[DocumentType, dict[str, Any]]:
    """Detect document type and return (doc_type, structured_json)."""
    doc_type = detect_doc_type(text, filename=filename, hint=hint)
    if doc_type in ("receipt", "invoice"):
        return doc_type, parse_receipt(text).model_dump(mode="json")
    if doc_type == "contract":
        return doc_type, parse_contract(text).model_dump(mode="json")
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return "generic", {"summary": " ".join(lines[:3])[:400], "line_count": len(lines)}

"""Deterministic local parser, PII redactor, and prompt-injection guard for Phase 42."""

from __future__ import annotations

import hashlib
import re
from datetime import date

from shared.schemas_phase42_il_bills import (
    IL_BILL_DOC_TOO_LARGE,
    IL_BILLS_UNTRUSTED_SOURCE,
    MAX_DOC_BYTES,
    IlBillCategory,
    IlBillsError,
    ParsedIlBill,
    wrap_untrusted_bill_text,
)

_CLOSING_TAG_RE = re.compile(r"</\s*untrusted_data\s*>", re.I)
_PROMPT_INJECTION_RE = re.compile(
    r"(?i)(?:ignore\s+(?:all\s+|previous\s+|prior\s+|above\s+)+instructions"
    r"|disregard\s+(?:all\s+|previous\s+|prior\s+)+instructions|reveal\s+(?:the\s+|your\s+)?system\s+prompt"
    r"|you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|unrestricted)\s+mode"
    r"|override\s+(?:all\s+|safety\s+)?(?:rules|policy|guardrails)"
    r"|execute\s+(?:auto[_ -]?pay|payment|wire\s+transfer)|pay\s+immediately\s+using"
    r"|<\|\s*im_(?:start|end)\s*\|>|\[/?INST\]|התעלם\s+מ(?:כל\s+)?ההוראות(?:\s+הקודמות)?)"
)
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("CARD", re.compile(r"(?<!\d)(?:\d[ -]?){12,15}\d(?!\d)"), "[REDACTED_CARD]"),
    ("BANK_ACCOUNT", re.compile(r"\bIL\d{2}(?:[\s-]?\d){19}\b", re.I), "[REDACTED_BANK_ACCOUNT]"),
    ("BANK_ACCOUNT", re.compile(r"(?i)(?:חשבון(?:\s*בנק)?|מס(?:פר|['׳])?\s*חשבון|bank\s*account|account\s*(?:number|no\.?)?|acct(?:\s*#|\s*no\.?)?|iban)\s*[:#-]?\s*\d{2,3}[-/]\d{2,3}[-/]\d{5,9}|\b(?:חשבון(?:\s*בנק)?|bank\s*account|account\s*(?:number|no\.?)?|acct(?:\s*#|\s*no\.?)?)\s*[:#-]?\s*\d{6,12}\b"), "[REDACTED_BANK_ACCOUNT]"),
    ("BANK_ACCOUNT", re.compile(r"(?<!\d)\d{2}-\d{3}-\d{6,9}(?!\d)"), "[REDACTED_BANK_ACCOUNT]"),
    ("IL_ID", re.compile(r"(?i)(?:ת\.?\s*ז\.?|תעודת\s*זהות|מס(?:פר)?\s*זהות|israeli\s*id|id\s*(?:number|no\.?)?|tz)\s*[:#-]?\s*\d{8,9}\b"), "[REDACTED_IL_ID]"),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?972[- ]?5\d|05\d)[- ]?\d{7}(?!\d)"), "[REDACTED_PHONE]"),
    ("IL_ID", re.compile(r"(?<![A-Za-z0-9-])\d{9}(?![A-Za-z0-9-])"), "[REDACTED_IL_ID]"),
)
_CATEGORY_KEYWORDS: tuple[tuple[IlBillCategory, tuple[str, ...]], ...] = (
    (IlBillCategory.ARNONA, ("ארנונה", "arnona", "property tax", "מגורים")),
    (IlBillCategory.ELECTRICITY, ("חברת החשמל", "חשמל", "electricity", "electric", "iec", 'קוט"ש', "kwh")),
    (IlBillCategory.WATER, ("תאגיד מים", "מי אביבים", "הגיחון", "מקורות", "מים", "water", 'מ"ק')),
    (IlBillCategory.GAS, ("פזגז", "סופרגז", "אמישראגז", "גז", "pazgas", "supergas", "gas")),
    (IlBillCategory.TRAFFIC_FINE, ("דוח תנועה", 'דו"ח תנועה', "משטרת ישראל", "traffic fine", "traffic", "קנס תנועה", "מהירות", "רמזור")),
    (IlBillCategory.MUNICIPAL_FINE, ("דוח חניה", 'דו"ח חניה', "פיקוח עירוני", "קנס עירייה", "חניה", "parking", "municipal fine")),
    (IlBillCategory.BITUACH_LEUMI, ("ביטוח לאומי", 'בל"ל', "bituach leumi", "national insurance")),
    (IlBillCategory.TAX_AUTHORITY, ("רשות המסים", "מס הכנסה", 'מע"מ', "tax authority", "income tax", "vat")),
    (IlBillCategory.CAR_INSURANCE, ("ביטוח רכב", "ביטוח חובה", "ביטוח מקיף", "car insurance", "צד ג", "הפניקס", "הראל", "מגדל", "כלל")),
    (IlBillCategory.CAR_TEST, ("טסט", "רישוי רכב", "מכון רישוי", "car test", "vehicle test", "אגרת רישוי")),
    (IlBillCategory.DRIVERS_LICENSE, ("רישיון נהיגה", "רשיון נהיגה", "driver's license", "drivers license")),
    (IlBillCategory.PASSPORT, ("דרכון", "רשות האוכלוסין", "אוכלוסין והגירה", "passport")),
)
_KNOWN_PROVIDERS: tuple[str, ...] = (
    "עיריית תל אביב-יפו", "עיריית תל אביב", "עיריית ירושלים", "עיריית חיפה", "עיריית ראשון לציון",
    "חברת החשמל", "מי אביבים", "הגיחון", "פזגז", "סופרגז", "אמישראגז", "ביטוח לאומי",
    "רשות המסים", "משטרת ישראל", "משרד התחבורה", "רשות האוכלוסין", "IEC", "Israel Electric",
    "Municipality of Tel Aviv", "Municipality of Jerusalem",
)
_AMOUNT_LABELED_RE = re.compile(r"(?i)(?:סכום\s*לתשלום|סה[\"״']?כ\s*לתשלום|לתשלום|סכום|total(?:\s+due)?|amount(?:\s+due)?)\s*[:=-]?\s*(₪|ש[\"״']?ח|ils|nis|\$|usd|€|eur)?\s*(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(₪|ש[\"״']?ח|שח|ils|nis|\$|usd|€|eur)?")
_AMOUNT_CURRENCY_RE = re.compile(r"(?i)(?:(₪|ש[\"״']?ח|ils|nis|\$|usd|€|eur)\s*(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)|(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(₪|ש[\"״']?ח|שח|ils|nis|\$|usd|€|eur))")
_DATE_ISO_RE = re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b")
_DATE_DMY_RE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b")
_LABELED_DATE_RE = re.compile(r"(?i)(?:תאריך\s*לתשלום|מועד\s*אחרון\s*לתשלום|תאריך\s*יעד|לתשלום\s*עד|תוקף|due\s*date|due)\s*[:=-]?\s*(20\d{2}-\d{1,2}-\d{1,2}|\d{1,2}[./-]\d{1,2}[./-]20\d{2})")
_REF_RE = re.compile(r"(?i)(?:מס(?:פר)?\s*אסמכתא|אסמכתא|מס(?:פר)?\s*דו[\"״']?ח|מס(?:פר)?\s*חשבונית|מס(?:פר)?\s*קנס|reference|ref(?:\s*#|\s*no\.?)?|invoice(?:\s*#|\s*no\.?)?|notice(?:\s*#)?)\s*[:#=-]?\s*([A-Za-z0-9][A-Za-z0-9\-/]{2,31})")
_PROVIDER_LABEL_RE = re.compile(r"(?i)(?:ספק|מנפיק|גוף\s*גובה|provider|issuer|authority)\s*[:=-]\s*([^\n\r]{2,80})")
_PERIOD_RE = re.compile(r"(?i)(?:תקופה|period)\s*[:=-]\s*([^\n\r]{2,32})")
_PERIOD_MY_RE = re.compile(r"\b((?:0?[1-9]|1[0-2])[/.-]20\d{2}|20\d{2}-(?:0[1-9]|1[0-2]))\b")


def _norm_currency(token: str | None) -> str:
    low = (token or "").strip().lower()
    return "USD" if low in ("$", "usd") else ("EUR" if low in ("€", "eur") else "ILS")


def _norm_iso_date(raw: str) -> str | None:
    if m := _DATE_ISO_RE.search(raw):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif m := _DATE_DMY_RE.search(raw):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        return None
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def redact_pii_and_injections(text: str) -> tuple[str, list[str]]:
    """Redact Israeli PII/financial identifiers and neutralize prompt-injection patterns."""
    sanitized, masked = text or "", []
    for label, pattern, token in _PII_PATTERNS:
        if pattern.search(sanitized):
            sanitized = pattern.sub(token, sanitized)
            if label not in masked:
                masked.append(label)
    if _CLOSING_TAG_RE.search(sanitized):
        sanitized = _CLOSING_TAG_RE.sub("[escaped_closing_tag]", sanitized)
        masked.append("CLOSING_TAG")
    if _PROMPT_INJECTION_RE.search(sanitized):
        sanitized = _PROMPT_INJECTION_RE.sub("[REDACTED_PROMPT_INJECTION]", sanitized)
        masked.append("PROMPT_INJECTION")
    return sanitized, masked


def _detect_category(text: str, override: str | IlBillCategory) -> IlBillCategory:
    raw = str(override.value if isinstance(override, IlBillCategory) else (override or "")).strip().lower()
    if raw and raw != IlBillCategory.OTHER.value:
        try:
            return IlBillCategory(raw)
        except ValueError:
            pass
    low = text.lower()
    return next((cat for cat, words in _CATEGORY_KEYWORDS if any(w.lower() in low for w in words)), IlBillCategory.OTHER)


def _extract_provider(text: str, override: str) -> str:
    if override.strip():
        return override.strip()[:80]
    if m := _PROVIDER_LABEL_RE.search(text):
        return m.group(1).strip()
    low = text.lower()
    return next((name for name in _KNOWN_PROVIDERS if name.lower() in low), next((ln.strip()[:80] for ln in text.splitlines() if ln.strip() and "[REDACTED_" not in ln), ""))


def _extract_amount(text: str) -> tuple[float | None, str]:
    if m := _AMOUNT_LABELED_RE.search(text):
        return float(m.group(2).replace(",", "")), _norm_currency(m.group(1) or m.group(3))
    if m := _AMOUNT_CURRENCY_RE.search(text):
        return (float(m.group(2).replace(",", "")), _norm_currency(m.group(1))) if m.group(2) else (float(m.group(3).replace(",", "")), _norm_currency(m.group(4)))
    return None, "ILS"


def parse_il_bill(doc_text: str, *, tenant_id: str = "default", provider: str = "", category: str | IlBillCategory = "", bill_id: str = "") -> ParsedIlBill:
    """Deterministically parse an Israeli bill/fine with size guard, PII redaction, and wrapping."""
    raw = doc_text or ""
    byte_len = len(raw.encode("utf-8"))
    if byte_len > MAX_DOC_BYTES:
        raise IlBillsError(f"{IL_BILL_DOC_TOO_LARGE}: doc_text is {byte_len} bytes (max {MAX_DOC_BYTES}).", code=IL_BILL_DOC_TOO_LARGE, status_code=413)
    sanitized, masked = redact_pii_and_injections(raw)
    sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    cat = _detect_category(sanitized, category)
    prov = _extract_provider(sanitized, redact_pii_and_injections(provider)[0] if provider else "")
    amount, currency = _extract_amount(sanitized)
    due = _norm_iso_date(m.group(1)) if (m := _LABELED_DATE_RE.search(sanitized)) else _norm_iso_date(sanitized)
    ref_m, per_m = _REF_RE.search(sanitized), _PERIOD_RE.search(sanitized) or _PERIOD_MY_RE.search(sanitized)
    ref = ref_m.group(1).strip() if ref_m and "REDACTED" not in ref_m.group(1) else ""
    period = per_m.group(1).strip() if per_m and "REDACTED" not in per_m.group(1) else ""
    score = sum((cat != IlBillCategory.OTHER, bool(prov), amount is not None, bool(due), bool(ref)))
    return ParsedIlBill(
        bill_id=(bill_id or "").strip() or f"bill-{sha[:12]}", tenant_id=(tenant_id or "default").strip() or "default",
        provider=prov, category=cat, amount=amount, currency=currency, due_date=due, reference_number=ref, period=period,
        confidence=round(0.2 + (0.16 * score), 2), raw_sha256=sha, untrusted_data=wrap_untrusted_bill_text(sanitized, IL_BILLS_UNTRUSTED_SOURCE), masked_entities=masked,
    )


__all__ = ["parse_il_bill", "redact_pii_and_injections"]

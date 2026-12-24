"""Normalization, renewal urgency classification, and PII redaction for Israeli bills."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from shared.schemas_israel_bills import BillCategory, RenewalUrgency

ANOMALY_THRESHOLD_PCT = 25.0
MAX_UNTRUSTED_LEN = 600

CATEGORY_LABELS_HE: dict[BillCategory, str] = {
    "arnona": "ארנונה",
    "electricity": "חשמל",
    "water": "מים",
    "car_insurance": "ביטוח רכב",
    "car_test": "טסט רכב",
    "passport": "דרכון",
    "drivers_license": "רישיון נהיגה",
}
_CATEGORY_ALIASES: tuple[tuple[BillCategory, tuple[str, ...]], ...] = (
    ("arnona", ("arnona", "ארנונה", "עירייה", "עיריית", "municipality")),
    ("electricity", ("electricity", "electric", "חשמל", "iec", "חברת החשמל")),
    ("water", ("water", "מים", "מי-", "תאגיד מים", "mei")),
    ("car_insurance", ("car_insurance", "car insurance", "ביטוח רכב", "insurance")),
    ("car_test", ("car_test", "car test", "טסט", "רישוי", "license test")),
    ("passport", ("passport", "דרכון", "רשות האוכלוסין")),
    ("drivers_license", ("drivers_license", "driver license", "רישיון נהיגה", "רישיון")),
)
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,})\b")),
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I)),
    ("PAN", re.compile(r"\b(?:\d[ -]*?){13,19}\b")),
    ("BANK_ACCOUNT", re.compile(r"\bIL\d{2}[0-9A-Za-z]{19}\b", re.I)),
    ("BANK_ACCOUNT", re.compile(r"(?:חשבון(?:\s+בנק)?|מספר\s+חשבון|account|acct|bank)\s*[:#-]?\s*\d[\d\s/\-]{3,24}\d", re.I)),
    ("IL_ID", re.compile(r"(?:ת\.?ז\.?|תעודת\s+זהות|\bID)\s*[:#-]?\s*\d{8,9}\b", re.I)),
    ("IL_ID", re.compile(r"(?<!\d)\d{9}(?!\d)")),
    ("LICENSE_PLATE", re.compile(r"\b\d{2,3}-\d{2,3}-\d{2,3}\b")),
    ("LICENSE_PLATE", re.compile(r"(?:מספר\s+רכב|לוחית(?:\s+רישוי)?|מס['׳]?\s+רישוי|license\s+plate|plate)\s*[:#-]?\s*\d{7,8}\b", re.I)),
    ("IL_PHONE", re.compile(r"\b05\d[-]?\d{7}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


def normalize_category(raw_category: str, provider: str = "") -> BillCategory:
    """Normalize Hebrew/English category or provider hints to a canonical BillCategory."""
    for candidate in ((raw_category or "").strip().lower(), (provider or "").strip().lower()):
        for cat, keywords in _CATEGORY_ALIASES:
            if candidate and (candidate == cat or any(kw in candidate for kw in keywords)):
                return cat
    raise ValueError(f"Unsupported bill category '{raw_category}'.")


def redact_israel_pii(text: str) -> tuple[str, list[str]]:
    """Strip secrets, PAN, bank accounts, 9-digit IL IDs, plates, phones, and emails."""
    masked, entities = text or "", []
    for label, pattern in _PII_PATTERNS:
        if pattern.search(masked):
            masked = pattern.sub(f"[REDACTED_{label}]", masked)
            if label not in entities:
                entities.append(label)
    return masked, entities


def classify_renewal_urgency(due_date_str: str, *, today: date | None = None) -> tuple[int, RenewalUrgency]:
    """Classify ISO YYYY-MM-DD deadline into overdue | urgent_7d | upcoming_30d | ok."""
    days = (date.fromisoformat(due_date_str.strip()[:10]) - (today or datetime.now(UTC).date())).days
    return days, ("overdue" if days < 0 else "urgent_7d" if days <= 7 else "upcoming_30d" if days <= 30 else "ok")

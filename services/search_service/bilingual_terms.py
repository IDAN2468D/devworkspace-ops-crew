"""Phase 10.2 bilingual Hebrew<->English DevOps/Cloud/AI terminology expansion."""

from __future__ import annotations

import re

# Canonical (Hebrew, English) technical term pairs; first English/Hebrew per key wins on reverse.
_BILINGUAL_PAIRS: tuple[tuple[str, str], ...] = (
    ("פריסה", "deployment"),
    ("שגיאה", "error"),
    ("שגיאות", "errors"),
    ("תקלה", "incident"),
    ("אירוע", "incident"),
    ("לוגים", "logs"),
    ("יומנים", "logs"),
    ("יומני רישום", "logs"),
    ("שירות", "service"),
    ("שירותים", "services"),
    ("מיקרוסרוויס", "microservice"),
    ("מיקרוסרוויסים", "microservices"),
    ("בסיס נתונים", "database"),
    ("מסד נתונים", "database"),
    ("מטמון", "cache"),
    ("זיכרון מטמון", "cache"),
    ("קאש", "cache"),
    ("קוברנטיס", "kubernetes"),
    ("דוקר", "docker"),
    ("קונטיינר", "container"),
    ("מכולה", "container"),
    ("אשכול", "cluster"),
    ("פוד", "pod"),
    ("פודים", "pods"),
    ("קפקא", "kafka"),
    ("תור הודעות", "message queue"),
    ("ניטור", "monitoring"),
    ("התראה", "alert"),
    ("התראות", "alerts"),
    ("זמן תגובה", "latency"),
    ("השהיה", "latency"),
    ("עומס", "load"),
    ("ביצועים", "performance"),
    ("זמינות", "availability"),
    ("שחזור", "rollback"),
    ("גיבוי", "backup"),
    ("אימות", "authentication"),
    ("הרשאות", "authorization rbac"),
    ("אבטחה", "security"),
    ("פגיעות", "vulnerability cve"),
    ("סוד", "secret"),
    ("סודות", "secrets"),
    ("תלות", "dependency"),
    ("תלויות", "dependencies"),
    ("רדיוס פגיעה", "blast radius"),
    ("גרף ידע", "knowledge graph"),
    ("חיפוש סמנטי", "semantic search"),
    ("אישור אנושי", "hitl human in the loop"),
    ("מגבלת קצב", "rate limit"),
    ("תקציב", "budget"),
    ("עלות", "cost"),
    ("סוכן", "agent"),
    ("סוכנים", "agents"),
    ("מודל", "model"),
    ("ניתוב", "routing"),
    ("בדיקות", "tests"),
    ("טסטים", "tests"),
    ("צינור", "pipeline"),
    ("תזמון", "scheduler"),
    ("רשת", "network"),
    ("פרוקסי", "proxy"),
    ("שער", "gateway"),
    ("מדיניות", "policy"),
    ("ביקורת", "audit"),
    ("מפרט", "spec"),
)

HE_TO_EN_TERMS: dict[str, str] = dict(_BILINGUAL_PAIRS)
EN_TO_HE_TERMS: dict[str, str] = {
    "deploy": "פריסה",
    "postgres": "בסיס נתונים",
    "k8s": "קוברנטיס",
    "rbac": "הרשאות",
    "cve": "פגיעות",
    "hitl": "אישור אנושי",
}
for _he, _en in _BILINGUAL_PAIRS:
    EN_TO_HE_TERMS.setdefault(_en, _he)
    if " " in _en and _en not in ("blast radius", "knowledge graph", "semantic search", "rate limit", "message queue"):
        EN_TO_HE_TERMS.setdefault(_en.split()[0], _he)

_HE_PREFIXES = ("ה", "ב", "ל", "מ", "ו", "ש", "כ")
_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u0590-\u05FF_-]+")
_HE_PHRASES = tuple(sorted((k for k in HE_TO_EN_TERMS if " " in k), key=len, reverse=True))
_EN_PHRASES = tuple(sorted((k for k in EN_TO_HE_TERMS if " " in k), key=len, reverse=True))


def _strip_hebrew_prefix(token: str) -> list[str]:
    """Return candidate stems by stripping 1-2 common Hebrew proclitic prefixes."""
    candidates = [token]
    if len(token) > 2 and token[0] in _HE_PREFIXES:
        stripped = token[1:]
        candidates.append(stripped)
        if len(stripped) > 2 and stripped[0] in _HE_PREFIXES:
            candidates.append(stripped[1:])
    return candidates


def extract_bilingual_expansions(query: str) -> list[str]:
    """Return ordered, deduplicated cross-lingual expansion terms not already in `query`."""
    cleaned = (query or "").strip()
    if not cleaned:
        return []
    lowered = cleaned.lower()
    tokens = [tok.lower() for tok in _TOKEN_RE.findall(cleaned)]
    seen_tokens: set[str] = set(tokens)
    expansions: list[str] = []

    def _add(candidate: str) -> None:
        for part in candidate.split():
            norm = part.lower()
            if norm not in seen_tokens:
                seen_tokens.add(norm)
                expansions.append(part)

    for phrase in _HE_PHRASES:
        if phrase in cleaned:
            _add(HE_TO_EN_TERMS[phrase])
    for phrase in _EN_PHRASES:
        if re.search(rf"\b{re.escape(phrase)}\b", lowered):
            _add(EN_TO_HE_TERMS[phrase])
    for tok in dict.fromkeys(tokens):
        if tok in EN_TO_HE_TERMS:
            _add(EN_TO_HE_TERMS[tok])
            continue
        for stem in _strip_hebrew_prefix(tok):
            if stem in HE_TO_EN_TERMS:
                _add(HE_TO_EN_TERMS[stem])
                break
    return expansions


def expand_bilingual_query(query: str) -> str:
    """Expand a Hebrew or English technical query with cross-lingual equivalents without duplicates."""
    cleaned = re.sub(r"\s+", " ", (query or "").strip())
    if not cleaned:
        return ""
    expansions = extract_bilingual_expansions(cleaned)
    return f"{cleaned} {' '.join(expansions)}" if expansions else cleaned

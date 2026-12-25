"""Phase 34A: Bilingual deterministic contract risk analyzer (Read-Only + HITL counter-drafts)."""

from __future__ import annotations

import re
from typing import Any

from services.ops_agent_service.guardrails import AgentGuardrails, wrap_untrusted_data
from shared.schemas_phase34_contract import (
    LEGAL_DISCLAIMER_HE,
    ContractAuditReport,
    ContractClauseCategory,
    ContractClauseFinding,
    ContractRiskSeverity,
)

_DEFAULT_GUARD = AgentGuardrails()
_CLOSE_TAG_RE = re.compile(r"</\s*untrusted_data\s*>", re.IGNORECASE)
_CLAUSE_RULES: tuple[tuple[ContractClauseCategory, ContractRiskSeverity, int, str, re.Pattern[str], str, str, str], ...] = (
    (
        "auto_renewal", "high", 25, "חידוש אוטומטי",
        re.compile(r"(חידוש\s+אוטומטי|מתחדש\s+אוטומטית|יתחדש\s+אוטומטית|הארכה\s+אוטומטית|auto[- ]?renew(?:al|s|ed)?|automatic(?:ally)?\s+renew)", re.I),
        "ההסכם עלול להתחדש ללא הסכמה אקטיבית מראש ולנעול אתכם לתקופה נוספת.",
        "ההסכם יחודש רק באישור מפורש ובכתב של שני הצדדים לפחות 30 יום לפני תום התקופה.",
        "Renewal requires explicit written consent of both parties at least 30 days prior to expiration.",
    ),
    (
        "exit_penalty", "high", 30, "קנס יציאה / פיצוי מוסכם ללא תקרה",
        re.compile(r"(קנס\s+יציאה|פיצוי\s+מוסכם|ללא\s+תקרה|עמלת\s+ביטול|דמי\s+ביטול|exit\s+penalt(?:y|ies)|early\s+termination\s+fee|liquidated\s+damages|no\s+cap)", re.I),
        "סעיף פיצוי או קנס יציאה גבוה מגביל את גמישות היציאה ועלול ליצור חשיפה כספית חריגה.",
        "כל צד רשאי לסיים את ההסכם בהודעה מוקדמת של 30 יום ללא קנס; פיצוי מוסכם יוגבל לחודש אחד לכל היותר.",
        "Either party may terminate with 30 days written notice without penalty; damages are capped at one month's fee.",
    ),
    (
        "non_compete", "high", 25, "אי-תחרות גורפת",
        re.compile(r"(אי[- ]?תחרות|הגבלת\s+עיסוק|מניעת\s+תחרות|non[- ]?compete|restrictive\s+covenant)", re.I),
        "תניית אי-תחרות רחבה עלולה להגביל העסקה או עבודה עתידית בתחום.",
        "הגבלת אי-התחרות תצומצם לסודיות מסחרית בלבד (NDA), ללא הגבלת עיסוק כללית.",
        "Replace broad non-compete obligations with narrowly tailored confidentiality and non-solicitation terms.",
    ),
    (
        "unilateral_change", "medium", 20, "שינוי חד-צדדי / העלאת מחיר ללא הגבלה",
        re.compile(r"(שינוי\s+חד[- ]?צדדי|רשאי\s+לשנות|לשנות\s+את\s+התנאים|העלאה\s+ללא\s+הגבלה|שיקול\s+דעתו\s+הבלעדי|unilateral(?:ly)?|sole\s+discretion|modify\s+at\s+any\s+time|unlimited\s+rent\s+increase)", re.I),
        "הצד השני רשאי לשנות תנאים או מחירים באופן חד-צדדי ללא הסכמתכם.",
        "כל שינוי במחיר או בתנאי ההסכם מחייב הסכמה מראש ובכתב; עדכון שנתי יוגבל למדד המחירים לצרכן.",
        "Any modification requires mutual written agreement; annual price adjustments are capped at CPI.",
    ),
    (
        "unlimited_liability", "critical", 35, "אחריות בלתי מוגבלת / שיפוי מלא",
        re.compile(r"(אחריות\s+בלתי\s+מוגבלת|ללא\s+הגבלת\s+אחריות|שיפוי\s+מלא|unlimited\s+liability|indemnify\s+without\s+limit|hold\s+harmless)", re.I),
        "חשיפה משפטית וכספית בלתי מוגבלת במקרה של תקלה, טעות או תביעת צד ג'.",
        "אחריות כל צד תהיה מוגבלת לסכום התמורה ששולמה בפועל במהלך 12 החודשים האחרונים בלבד.",
        "Aggregate liability of either party is capped at total fees paid in the preceding 12 months.",
    ),
    (
        "deposit_trap", "medium", 15, "סיכון פיקדון / ערבות",
        re.compile(r"(חילוט\s+פיקדון|שטר\s+חוב|ערבות\s+ללא\s+התראה|אינו\s+ניתן\s+להחזרה|forfeit\s+deposit|non[- ]?refundable)", re.I),
        "מנגנון מימוש פיקדון או ערבות ללא תקופת התראה מסכן כסף זמין.",
        "מימוש פיקדון או ערבות יותנה בהתראה מוקדמת של 14 ימים בכתב להסדרת הליקוי.",
        "Any draw on a security deposit requires 14 days prior written notice and opportunity to cure.",
    ),
)
_DEADLINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b"),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,3}\s+(?:ימים|יום|חודשים|חודש)\s+(?:מראש|לפני|הודעה\s+מוקדמת)\b"),
    re.compile(r"\b\d{1,3}\s+(?:days?|months?)\s+(?:prior\s+)?notice\b", re.I),
)


def _isolate_contract_text(raw_text: str) -> str:
    cleaned = _CLOSE_TAG_RE.sub("[/untrusted_data]", (raw_text or "").strip())
    decision = _DEFAULT_GUARD.check_untrusted_data(cleaned[:4000], source="contract_doc")
    return decision.sanitized_text if decision.allowed else wrap_untrusted_data(cleaned[:1200], source="contract_doc")


def extract_contract_deadlines(contract_text: str) -> list[str]:
    """Extract candidate renewal, expiration, and advance-notice deadlines from contract text."""
    seen: list[str] = []
    for pat in _DEADLINE_PATTERNS:
        for match in pat.finditer(contract_text or ""):
            token = match.group(0).strip()
            if token and token not in seen:
                seen.append(token)
    return seen[:20]


def _severity_from_score(score: int) -> ContractRiskSeverity:
    return "critical" if score >= 75 else "high" if score >= 50 else "medium" if score >= 25 else "low"


def audit_contract_text(contract_text: str, *, contract_title: str = "Untitled Contract", tenant_id: str = "default") -> ContractAuditReport:
    """Run deterministic bilingual redline audit and always append the legal disclaimer."""
    raw = (contract_text or "").strip()
    isolated = _isolate_contract_text(raw)
    findings: list[ContractClauseFinding] = []
    total_score = 0
    for cat, sev, weight, title_he, pat, expl_he, counter_he, counter_en in _CLAUSE_RULES:
        match = pat.search(raw)
        if not match:
            continue
        excerpt = raw[max(0, match.start() - 45) : min(len(raw), match.end() + 45)].replace("\n", " ").strip()
        findings.append(ContractClauseFinding(
            category=cat, severity=sev, title_he=title_he, excerpt=excerpt,
            risk_explanation_he=expl_he, suggested_counter_he=counter_he, suggested_counter_en=counter_en, weight=weight,
        ))
        total_score += weight
    risk_score = min(100, total_score)
    risk_level = _severity_from_score(risk_score)
    summary_he = (
        f"זוהו {len(findings)} סעיפי סיכון ({', '.join(f.title_he for f in findings)}) בציון סיכון {risk_score}/100 ({risk_level})."
        if findings else f"לא זוהו סעיפים חריגים בכללי הבדיקה הבסיסיים (ציון סיכון {risk_score}/100)."
    )
    return ContractAuditReport(
        contract_title=contract_title, tenant_id=(tenant_id or "default").strip() or "default",
        risk_score=risk_score, risk_level=risk_level, findings=findings,
        renewal_deadlines=extract_contract_deadlines(raw), isolated_excerpt=isolated[:800],
        summary_he=summary_he, read_only=True, disclaimer=LEGAL_DISCLAIMER_HE,
    )


def propose_contract_counter_draft(*, contract_title: str = "Untitled Contract", clauses: list[str] | None = None, tenant_id: str = "default") -> dict[str, Any]:
    """Return a HITL-gated counter-clause draft proposal (never auto-sent or auto-signed)."""
    tid = (tenant_id or "default").strip() or "default"
    body = [c.strip() for c in (clauses or []) if c.strip()] or ["בקשה להסרת חידוש אוטומטי והגבלת קנס יציאה/אחריות לתקרה סבירה."]
    return {
        "ok": True, "contract_title": contract_title, "tenant_id": tid,
        "hitl_required": True, "executed": False, "allow_auto_approve": False,
        "approval_action": "contract_counter_draft", "risk_level": "HIGH",
        "draft_clauses": body, "disclaimer": LEGAL_DISCLAIMER_HE,
    }


__all__ = ["LEGAL_DISCLAIMER_HE", "audit_contract_text", "extract_contract_deadlines", "propose_contract_counter_draft"]

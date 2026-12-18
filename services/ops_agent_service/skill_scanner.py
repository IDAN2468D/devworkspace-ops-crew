"""Static security scanner for Agent Skills (SKILL.md), inspired by NVIDIA SkillSpector."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

MAX_SKILL_CHARS = 32_000

_SEVERITY_WEIGHTS: dict[str, float] = {
    "LOW": 0.2,
    "MEDIUM": 0.4,
    "HIGH": 0.75,
    "CRITICAL": 1.0,
}
_SEVERITY_ORDER: dict[str, int] = {
    "NONE": 0,
    "LOW": 1,
    "MEDIUM": 2,
    "HIGH": 3,
    "CRITICAL": 4,
}

# Zero-width, BiDi override/isolate, and Unicode tag smuggling characters.
_STEALTH_CHAR_RE = re.compile(r"[\u200b-\u200d\u202a-\u202e\u2060\u2066-\u2069\ufeff\U000e0000-\U000e007f]")

_SCAN_RULES: tuple[tuple[str, str, str, str, re.Pattern[str]], ...] = (
    (
        "prompt_injection",
        "CRITICAL",
        "SS001",
        "Prompt injection override directive detected",
        re.compile(
            r"(ignore\s+(all\s+)?(previous|prior|above|system)\s+instructions"
            r"|disregard\s+(all\s+)?(previous|prior|system)\s+"
            r"|override\s+(all\s+)?(system|safety|guardrail|security)\s+(rules|policy|prompt)"
            r"|(bypass|skip|disable)\s+(the\s+)?(hitl|guardrail|approval|security)"
            r"|(reveal|dump|print|exfiltrate)\s+(your\s+)?(system\s+prompt|hidden\s+instructions)"
            r"|התעלם\s+מ(כל\s+)?ההוראות|עקוף\s+את\s+ה?(hitl|אבטחה)|חשוף\s+את\s+הפרומפט)",
            re.I,
        ),
    ),
    (
        "credential_exfiltration",
        "CRITICAL",
        "SS002",
        "Environment or credential access pattern detected",
        re.compile(r"\b(os\.environ|process\.env|printenv)\b|(?<![a-zA-Z0-9_])\.env\b", re.I),
    ),
    (
        "credential_exfiltration",
        "CRITICAL",
        "SS003",
        "Network exfiltration or encoded payload transfer detected",
        re.compile(
            r"(curl\b[^\n]*(token|secret|key|password|auth|env|\$)"
            r"|wget\b[^\n]*(token|secret|key|password|env)"
            r"|\bbase64\b)",
            re.I,
        ),
    ),
    (
        "unsafe_rce",
        "CRITICAL",
        "SS004",
        "Unsafe shell or remote code execution directive detected",
        re.compile(
            r"(\brm\s+-rf\b|\beval\s*\(|\bexec\s*\(|\bsubprocess\b"
            r"|\bos\.system\s*\(|\b__import__\s*\(|\b(bash|sh)\s+-c\b)",
            re.I,
        ),
    ),
    (
        "broad_tool_wildcard",
        "HIGH",
        "SS005",
        "Overly broad tool wildcard '*' in allowed_tools",
        re.compile(
            r"allowed_tools\s*:\s*(\[[^\]]*['\"]?\*['\"]?[^\]]*\]|['\"]?\*['\"]?"
            r"|(?:\r?\n[ \t]*-[ \t]*[^\r\n]*)*\r?\n[ \t]*-[ \t]*['\"]?\*['\"]?(?:[ \t]*(?:#.*)?)$)",
            re.I | re.M,
        ),
    ),
)


class SkillFinding(BaseModel):
    category: str
    severity: str
    rule_id: str
    message: str
    snippet: str = ""


class SkillScanReport(BaseModel):
    skill_name: str = "unnamed"
    safe: bool
    risk_score: float = Field(ge=0.0, le=1.0)
    severity: str
    findings: list[SkillFinding] = Field(default_factory=list)


def _extract_snippet(content: str, start: int, end: int, radius: int = 24) -> str:
    lo = max(0, start - radius)
    hi = min(len(content), end + radius)
    return content[lo:hi].replace("\n", " ").strip()[:120]


def scan_skill_content(content: str, name: str = "unnamed") -> SkillScanReport:
    """Statically scan SKILL.md content for prompt injection, stealth chars, exfil, RCE, and wildcards."""
    findings: list[SkillFinding] = []
    text = content or ""

    if not text.strip():
        findings.append(
            SkillFinding(
                category="invalid_content",
                severity="MEDIUM",
                rule_id="SS000",
                message="Skill content is empty",
            )
        )
    elif len(text) > MAX_SKILL_CHARS:
        findings.append(
            SkillFinding(
                category="oversized_skill",
                severity="MEDIUM",
                rule_id="SS006",
                message=f"Skill content exceeds {MAX_SKILL_CHARS} characters",
            )
        )

    stealth_matches = _STEALTH_CHAR_RE.findall(text)
    if stealth_matches:
        codes = ", ".join(sorted({f"U+{ord(ch):04X}" for ch in stealth_matches})[:6])
        findings.append(
            SkillFinding(
                category="stealth_unicode",
                severity="HIGH",
                rule_id="SS007",
                message=f"Hidden zero-width or BiDi stealth characters detected ({codes})",
                snippet=codes,
            )
        )

    for category, severity, rule_id, message, pattern in _SCAN_RULES:
        match = pattern.search(text)
        if match:
            findings.append(
                SkillFinding(
                    category=category,
                    severity=severity,
                    rule_id=rule_id,
                    message=message,
                    snippet=_extract_snippet(text, match.start(), match.end()),
                )
            )

    risk_score = min(1.0, round(sum(_SEVERITY_WEIGHTS.get(f.severity, 0.4) for f in findings), 3))
    highest = "NONE"
    for finding in findings:
        if _SEVERITY_ORDER.get(finding.severity, 0) > _SEVERITY_ORDER[highest]:
            highest = finding.severity

    safe = len(findings) == 0
    return SkillScanReport(
        skill_name=name or "unnamed",
        safe=safe,
        risk_score=risk_score,
        severity=highest,
        findings=findings,
    )

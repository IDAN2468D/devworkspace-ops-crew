"""Open Agent Skills (SKILL.md) parser, security-gated registry, progressive disclosure, and HITL distillation."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from services.ops_agent_service.skill_scanner import SkillScanReport, scan_skill_content

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[\u0590-\u05ff]+")

_BILINGUAL_MAP: dict[str, tuple[str, ...]] = {
    "מייל": ("email", "gmail", "mail", "inbox"),
    "מיילים": ("email", "gmail", "mail", "inbox"),
    "אימייל": ("email", "gmail", "mail", "inbox"),
    "אימיילים": ("email", "gmail", "mail", "inbox"),
    "דואר": ("email", "gmail", "mail"),
    "גיטהאב": ("github", "pr", "issue", "repo"),
    "קוד": ("github", "code", "pr", "review"),
    "יומן": ("calendar", "event", "meeting", "schedule"),
    "פגישה": ("calendar", "event", "meeting"),
    "דרייב": ("drive", "files", "docs", "folder"),
    "מסד": ("database", "postgres", "sql", "db"),
    "אבטחה": ("security", "audit", "guardrail", "scan"),
    "תקלה": ("incident", "triage", "ops", "alert"),
    "תקרית": ("incident", "triage", "ops", "alert"),
    "סיכום": ("summary", "triage", "digest", "report"),
}


class SkillSummary(BaseModel):
    name: str
    description: str
    domain: str = "general"
    version: str = "1.0.0"
    allowed_tools: list[str] = Field(default_factory=list)


class SkillDefinition(SkillSummary):
    body: str = ""
    raw_content: str = ""


class ProgressiveDisclosureResult(BaseModel):
    summaries: list[SkillSummary] = Field(default_factory=list)
    activated: list[SkillDefinition] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)


class SkillProposal(BaseModel):
    action_type: str = "skill_register_proposal"
    risk_level: str = "MEDIUM"
    requires_hitl: bool = True
    auto_activated: bool = False
    status: str = "pending_hitl"
    tenant_id: str
    skill_name: str
    domain: str
    tools_used: list[str] = Field(default_factory=list)
    skill_md: str
    scan_report: SkillScanReport


def _unquote(val: str) -> str:
    val = val.strip()
    return val[1:-1].strip() if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'} else val


def _parse_frontmatter(raw_yaml: str) -> dict[str, str | list[str]]:
    data: dict[str, str | list[str]] = {}
    list_key: str | None = None
    for raw_line in raw_yaml.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- ") and list_key is not None:
            item = _unquote(line[2:])
            if item and isinstance(data.get(list_key), list):
                data[list_key].append(item)  # type: ignore[union-attr]
            continue
        if ":" not in line:
            continue
        key, _, raw_val = line.partition(":")
        key, val = key.strip(), raw_val.strip()
        if not val:
            data[key], list_key = [], key
        elif val.startswith("[") and val.endswith("]"):
            data[key] = [_unquote(p) for p in val[1:-1].split(",") if _unquote(p)]
            list_key = None
        else:
            data[key], list_key = _unquote(val), None
    return data


def parse_skill_md(content: str) -> SkillDefinition:
    """Parse an Open Agent Skills SKILL.md document into a SkillDefinition."""
    match = _FRONTMATTER_RE.match(content or "")
    if not match:
        raise ValueError("SKILL.md must start with valid YAML frontmatter delimited by '---'")
    meta = _parse_frontmatter(match.group(1))
    name, description = str(meta.get("name", "")).strip(), str(meta.get("description", "")).strip()
    if not name or not description:
        raise ValueError("SKILL.md frontmatter requires non-empty 'name' and 'description'")
    raw_tools = meta.get("allowed_tools", [])
    tools = [raw_tools] if isinstance(raw_tools, str) and raw_tools else list(raw_tools)
    return SkillDefinition(
        name=name, description=description, domain=str(meta.get("domain", "general")).strip() or "general",
        version=str(meta.get("version", "1.0.0")).strip() or "1.0.0", allowed_tools=tools,
        body=content[match.end() :].strip(), raw_content=content,
    )


def _expand_tokens(text: str) -> set[str]:
    tokens = {t.lower() for t in _TOKEN_RE.findall(text or "") if len(t) >= 2}
    expanded = set(tokens)
    for tok in tokens:
        if tok in _BILINGUAL_MAP:
            expanded.update(_BILINGUAL_MAP[tok])
        for root, mapped in _BILINGUAL_MAP.items():
            if len(tok) > 2 and tok.endswith(root) and tok[0] in {"ב", "ה", "ו", "כ", "ל", "מ", "ש"}:
                expanded.update(mapped)
    return expanded


class SkillRegistry:
    """Security-gated in-memory registry for Agent Skills with progressive disclosure."""

    def __init__(self) -> None:
        self._skills: dict[str, SkillDefinition] = {}
        self._reports: dict[str, SkillScanReport] = {}

    def register(self, content: str) -> SkillDefinition:
        """Scan and parse SKILL.md; register ONLY if SkillScanner marks it safe."""
        try:
            parsed = parse_skill_md(content)
        except ValueError:
            report = scan_skill_content(content, name="unnamed")
            if not report.safe:
                reasons = "; ".join(f"{f.rule_id}:{f.category}" for f in report.findings)
                raise ValueError(f"Unsafe skill blocked by scanner: {reasons}") from None
            raise
        report = scan_skill_content(content, name=parsed.name)
        if not report.safe or any(tool.strip() == "*" for tool in parsed.allowed_tools):
            reasons = "; ".join(f"{f.rule_id}:{f.category}" for f in report.findings) or "wildcard_tool"
            raise ValueError(f"Unsafe skill '{parsed.name}' blocked by scanner: {reasons}")
        self._skills[parsed.name] = parsed
        self._reports[parsed.name] = report
        return parsed

    def get(self, name: str) -> SkillDefinition | None:
        return self._skills.get(name)

    def get_scan_report(self, name: str) -> SkillScanReport | None:
        return self._reports.get(name)

    def list_summaries(self) -> list[SkillSummary]:
        return [SkillSummary(**s.model_dump(exclude={"body", "raw_content"})) for s in self._skills.values()]

    def match_skills_for_prompt(
        self, prompt: str, domain: str | None = None, max_skills: int = 3
    ) -> ProgressiveDisclosureResult:
        """Progressive disclosure: compact summaries for all skills, full body only for top matches."""
        query_tokens, domain_norm = _expand_tokens(prompt), (domain or "").strip().lower()
        scored: list[tuple[float, SkillDefinition]] = []
        for skill in self._skills.values():
            skill_tokens = _expand_tokens(f"{skill.name} {skill.description} {skill.domain} {' '.join(skill.allowed_tools)}")
            score = float(len(query_tokens & skill_tokens)) + (2.5 if domain_norm and skill.domain.lower() == domain_norm else 0.0)
            scored.append((round(score, 3), skill))
        scored.sort(key=lambda item: (-item[0], item[1].name))
        return ProgressiveDisclosureResult(
            summaries=[SkillSummary(**s.model_dump(exclude={"body", "raw_content"})) for _, s in scored],
            activated=[s for sc, s in scored if sc > 0][: max(0, max_skills)],
            scores={s.name: sc for sc, s in scored},
        )


def distill_run_to_skill_proposal(
    run_summary: str, domain: str, tools_used: list[str], tenant_id: str, *, skill_name: str | None = None
) -> SkillProposal:
    """Distill a successful APEV run into a pre-scanned, HITL-gated SKILL.md proposal (never auto-activates)."""
    clean_domain = re.sub(r"[^a-z0-9_-]", "-", (domain or "ops").lower()).strip("-") or "ops"
    resolved_name = skill_name or f"{clean_domain}-distilled-workflow"
    safe_tools = [t.strip() for t in tools_used if t and t.strip()]
    tools_yaml = ", ".join(f'"{t}"' for t in safe_tools)
    summary_clean = (run_summary or "Distilled APEV workflow").strip()
    desc = summary_clean.splitlines()[0][:120].replace('"', "'")
    skill_md = (
        f"---\nname: {resolved_name}\ndescription: \"Distilled {clean_domain} procedure: {desc}\"\n"
        f"domain: {clean_domain}\nversion: 1.0.0\nallowed_tools: [{tools_yaml}]\n---\n\n"
        f"# {resolved_name}\n\n## Distilled Procedure\n{summary_clean}\n"
    )
    report = scan_skill_content(skill_md, name=resolved_name)
    return SkillProposal(
        tenant_id=tenant_id, skill_name=resolved_name, domain=clean_domain, tools_used=safe_tools,
        skill_md=skill_md, scan_report=report, status="pending_hitl" if report.safe else "blocked_by_scanner",
    )

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from services.ops_agent_service.guardrails import INJECTION_PATTERNS, wrap_untrusted_data

DEFAULT_TOOL_OUTPUT_TOKEN_LIMIT = 2000
_ERROR_TRACE_RE = re.compile(
    r"(traceback \(most recent call last\)|file \"[^\"]+\", line \d+|\b(?:\w*error|\w*exception|failed|fatal|critical|panic)\b|^\s+at\s+\S+)",
    re.I,
)


class ContextBudget(BaseModel):
    total_tokens: int = Field(default=8000, ge=256)
    system_ratio: float = 0.15
    memory_ratio: float = 0.20
    rag_ratio: float = 0.40
    tools_ratio: float = 0.25

    @property
    def system_budget(self) -> int:
        return int(self.total_tokens * self.system_ratio)

    @property
    def memory_budget(self) -> int:
        return int(self.total_tokens * self.memory_ratio)

    @property
    def rag_budget(self) -> int:
        return int(self.total_tokens * self.rag_ratio)

    @property
    def tools_budget(self) -> int:
        return int(self.total_tokens * self.tools_ratio)


class ContextSnippet(BaseModel):
    doc_id: str
    content: str
    score: float = Field(default=1.0, ge=0.0, le=1.0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str = "rag"


class ContextReport(BaseModel):
    total_tokens_used: int
    total_budget: int
    dropped_low_relevance: int = 0
    dropped_duplicates: int = 0
    dropped_poisoned: int = 0
    history_compressed: bool = False
    tool_output_compressed: bool = False


def estimate_tokens(text: str) -> int:
    """Fast deterministic token approximation (~4 chars/token)."""
    return max(1, len(text) // 4) if text else 0


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    if max_tokens <= 0 or not text:
        return ""
    max_chars = max_tokens * 4
    if len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - 3)].rstrip() + "..."


def _is_poisoned(text: str) -> bool:
    return any(pattern.search(text) for _, pattern in INJECTION_PATTERNS)


class ContextManager:
    """Manages token budgets, anti-poisoning, deduplication, and tiered compression."""

    def __init__(self, budget: ContextBudget | None = None, min_relevance: float = 0.35) -> None:
        self.budget = budget or ContextBudget()
        self.min_relevance = min_relevance

    def prune_and_dedupe_snippets(self, snippets: list[ContextSnippet]) -> tuple[list[ContextSnippet], int, int, int]:
        """Filter low-relevance, poisoned, and duplicate snippets (newest timestamp wins)."""
        dropped_low = dropped_dup = dropped_poisoned = 0
        seen_hashes: set[str] = set()
        seen_doc_ids: set[str] = set()
        kept: list[ContextSnippet] = []

        for item in sorted(snippets, key=lambda s: s.timestamp, reverse=True):
            if item.score < self.min_relevance:
                dropped_low += 1
                continue
            if _is_poisoned(item.content):
                dropped_poisoned += 1
                continue
            digest = hashlib.sha256(item.content.strip().lower().encode("utf-8")).hexdigest()[:16]
            if digest in seen_hashes or item.doc_id in seen_doc_ids:
                dropped_dup += 1
                continue
            seen_hashes.add(digest)
            seen_doc_ids.add(item.doc_id)
            kept.append(item)
        kept.sort(key=lambda s: s.score, reverse=True)
        return kept, dropped_low, dropped_dup, dropped_poisoned

    def compress_history(self, turns: list[dict[str, Any]], max_tokens: int | None = None) -> tuple[str, bool]:
        """Keep recent turns verbatim and compress older turns into a rolling summary."""
        limit = max_tokens if max_tokens is not None else self.budget.memory_budget
        if not turns:
            return "", False
        full_text = "\n".join(f"{t.get('role', 'user')}: {t.get('content', '')}" for t in turns)
        if estimate_tokens(full_text) <= limit:
            return full_text, False
        recent, older = turns[-4:], turns[:-4]
        older_summary = "; ".join(f"{t.get('role', 'user')}={str(t.get('content', ''))[:60]}" for t in older[-6:])
        summary_line = f"[Rolling Summary ({len(older)} earlier turns)]: {older_summary}" if older else ""
        recent_block = "\n".join(f"{t.get('role', 'user')}: {t.get('content', '')}" for t in recent)
        return truncate_to_tokens(f"{summary_line}\n{recent_block}".strip(), limit), True

    def compress_tool_output(
        self, output: str, *, max_tokens: int = DEFAULT_TOOL_OUTPUT_TOKEN_LIMIT, tail_lines: int = 15,
    ) -> tuple[str, bool]:
        """Compress tool outputs >max_tokens while preserving errors, stack traces, and last N lines."""
        orig_tokens = estimate_tokens(output)
        if orig_tokens <= max_tokens:
            return output, False
        lines = output.splitlines()
        tail_start = max(0, len(lines) - tail_lines)
        tail_block = lines[tail_start:]
        important: list[str] = []
        in_trace = False
        for line in lines[:tail_start]:
            if _ERROR_TRACE_RE.search(line):
                important.append(line)
                in_trace = "traceback" in line.lower() or 'file "' in line.lower()
            elif in_trace and (line.startswith("  ") or line.startswith("\t")):
                important.append(line)
            else:
                in_trace = False
        header = f"[Compressed Tool Output: ~{orig_tokens} tokens -> {len(important)} error/trace lines + last {len(tail_block)} lines]"
        tail_text = "[Last Lines]:\n" + "\n".join(tail_block)
        rem = max(64, max_tokens - estimate_tokens(header) - estimate_tokens(tail_text) - 16)
        err_text = "[Errors & Stack Traces]:\n" + truncate_to_tokens("\n".join(important), rem) if important else ""
        return truncate_to_tokens("\n\n".join(p for p in (header, err_text, tail_text) if p), max_tokens), True

    def assemble(
        self,
        *,
        system_note: str,
        user_prompt: str,
        memory_block: str = "",
        snippets: list[ContextSnippet] | None = None,
        tool_output: str = "",
    ) -> tuple[str, ContextReport]:
        """Assemble a budget-bounded prompt and return diagnostic budget telemetry."""
        parts: list[str] = []
        if system_note:
            parts.append(truncate_to_tokens(system_note, self.budget.system_budget))
        if memory_block:
            parts.append(truncate_to_tokens(memory_block, self.budget.memory_budget))

        dropped_low = dropped_dup = dropped_poisoned = 0
        if snippets:
            kept, dropped_low, dropped_dup, dropped_poisoned = self.prune_and_dedupe_snippets(snippets)
            rag_lines, rag_tokens = [], 0
            for snip in kept:
                line = f"[{snip.source}:{snip.doc_id} score={snip.score:.2f}] {snip.content}"
                tks = estimate_tokens(line)
                if rag_tokens + tks > self.budget.rag_budget:
                    break
                rag_lines.append(line)
                rag_tokens += tks
            if rag_lines:
                parts.append("[מקורות RAG מאומתים]:\n" + wrap_untrusted_data("\n".join(rag_lines), "rag"))

        tool_compressed = False
        if tool_output:
            comp_out, tool_compressed = self.compress_tool_output(tool_output)
            parts.append(truncate_to_tokens(comp_out, self.budget.tools_budget))

        parts.append(truncate_to_tokens(user_prompt, self.budget.tools_budget))
        assembled = "\n\n".join(p for p in parts if p)
        report = ContextReport(
            total_tokens_used=estimate_tokens(assembled),
            total_budget=self.budget.total_tokens,
            dropped_low_relevance=dropped_low,
            dropped_duplicates=dropped_dup,
            dropped_poisoned=dropped_poisoned,
            history_compressed=estimate_tokens(memory_block) > self.budget.memory_budget,
            tool_output_compressed=tool_compressed,
        )
        return assembled, report

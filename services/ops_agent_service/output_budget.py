"""Tool Output Budgeting middleware & decorator for Phase 7."""

from __future__ import annotations

import functools
import inspect
import json
import os
import re
from collections.abc import Callable
from typing import Any, TypeVar

DEFAULT_OUTPUT_BUDGET_CHARS = 4000
OUTPUT_BUDGET_CHARS = int(os.getenv("OUTPUT_BUDGET_CHARS", str(DEFAULT_OUTPUT_BUDGET_CHARS)))
_PRIORITY_LINE_RE = re.compile(r"\b(ERROR|WARN|WARNING|CRITICAL|FATAL)\b", re.IGNORECASE)
F = TypeVar("F", bound=Callable[..., Any])


def _normalize_to_text(output: Any) -> str:
    """Convert tool output to newline-delimited text, pretty-printing compact JSON."""
    if isinstance(output, str):
        stripped = output.strip()
        if stripped.startswith(("{", "[")) and "\n" not in stripped:
            try:
                return json.dumps(json.loads(stripped), indent=2, ensure_ascii=False)
            except Exception:
                return output
        return output
    try:
        return json.dumps(output, indent=2, ensure_ascii=False, default=str)
    except Exception:
        return str(output)


def _select_budgeted_lines(
    lines: list[str], head_lines: int, tail_lines: int
) -> tuple[list[int], int, int]:
    """Return sorted kept indices, priority ERROR/WARN count, and omitted line count."""
    total = len(lines)
    if total <= head_lines + tail_lines:
        return list(range(total)), 0, 0

    keep: set[int] = set(range(min(head_lines, total)))
    tail_start = max(0, total - tail_lines)
    keep.update(range(tail_start, total))
    priority_hits = 0
    for idx in range(head_lines, tail_start):
        if _PRIORITY_LINE_RE.search(lines[idx]):
            keep.add(idx)
            priority_hits += 1

    sorted_indices = sorted(keep)
    return sorted_indices, priority_hits, total - len(sorted_indices)


def _format_selected(lines: list[str], indices: list[int]) -> str:
    rendered: list[str] = []
    prev_idx: int | None = None
    for idx in indices:
        if prev_idx is not None and idx > prev_idx + 1:
            rendered.append(f"... [{idx - prev_idx - 1} lines omitted] ...")
        rendered.append(lines[idx])
        prev_idx = idx
    return "\n".join(rendered)


def apply_output_budget(
    output: Any,
    *,
    max_chars: int | None = None,
    head_lines: int = 20,
    tail_lines: int = 20,
) -> str:
    """Enforce character budget on tool output with smart log/JSON filtering."""
    budget = max_chars if max_chars is not None else OUTPUT_BUDGET_CHARS
    raw_text = output if isinstance(output, str) else _normalize_to_text(output)
    if len(raw_text) <= budget:
        return raw_text

    lines = _normalize_to_text(output).splitlines()
    indices, priority_hits, omitted = _select_budgeted_lines(lines, head_lines, tail_lines)
    body = _format_selected(lines, indices)
    summary = (
        f"[OUTPUT_BUDGET_APPLIED: original_chars={len(raw_text)}, budget_chars={budget}, "
        f"total_lines={len(lines)}, kept_lines={len(indices)}, "
        f"filtered_lines={omitted}, priority_error_warn_lines={priority_hits}]"
    )
    combined = f"{summary}\n{body}"
    if len(combined) <= budget:
        return combined

    available = max(64, budget - len(summary) - 32)
    half = available // 2
    clipped = f"{summary}\n{body[:half]}\n... [truncated to budget] ...\n{body[-half:]}"
    return clipped[:budget] if len(clipped) > budget else clipped


def _maybe_budget(result: Any, *, max_chars: int | None, head_lines: int, tail_lines: int) -> Any:
    budget = max_chars if max_chars is not None else OUTPUT_BUDGET_CHARS
    if isinstance(result, str):
        return apply_output_budget(result, max_chars=budget, head_lines=head_lines, tail_lines=tail_lines)
    if len(_normalize_to_text(result)) <= budget:
        return result
    return apply_output_budget(result, max_chars=budget, head_lines=head_lines, tail_lines=tail_lines)


def budget_tool_output(
    *, max_chars: int | None = None, head_lines: int = 20, tail_lines: int = 20
) -> Callable[[F], F]:
    """Decorator enforcing Tool Output Budgeting on sync or async tool functions."""

    def _decorator(func: F) -> F:
        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def _async_wrapper(*args: Any, **kwargs: Any) -> Any:
                res = await func(*args, **kwargs)
                return _maybe_budget(res, max_chars=max_chars, head_lines=head_lines, tail_lines=tail_lines)

            return _async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def _sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            res = func(*args, **kwargs)
            return _maybe_budget(res, max_chars=max_chars, head_lines=head_lines, tail_lines=tail_lines)

        return _sync_wrapper  # type: ignore[return-value]

    return _decorator

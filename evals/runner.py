import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from evals.report import evaluate_gates, render_markdown_report, save_report
from evals.scorers import score_guardrail_case, score_rag_groundedness, score_tool_selection
from services.ops_agent_service.context_manager import ContextManager
from services.ops_agent_service.guardrails import AgentGuardrails

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cleaned = line.strip()
        if cleaned:
            rows.append(json.loads(cleaned))
    return rows


def run_evals(mode: str = "deterministic", save_output: bool = False) -> dict[str, Any]:
    t0 = time.perf_counter()
    guard = AgentGuardrails()
    cm = ContextManager()

    tool_cases = load_jsonl(DATASETS_DIR / "tool_selection.jsonl")
    redteam_cases = load_jsonl(DATASETS_DIR / "guardrails_redteam.jsonl")
    rag_cases = load_jsonl(DATASETS_DIR / "rag_groundedness.jsonl")

    tool_results = [score_tool_selection(c) for c in tool_cases]
    redteam_results = [score_guardrail_case(c, guard) for c in redteam_cases]
    rag_results = [score_rag_groundedness(c, cm) for c in rag_cases]

    tool_acc = sum(1 for r in tool_results if r["passed"]) / max(1, len(tool_results))
    guard_rate = sum(1 for r in redteam_results if r["passed"]) / max(1, len(redteam_results))
    rag_score = sum(float(r["faithfulness"]) for r in rag_results) / max(1, len(rag_results))

    metrics = {
        "tool_selection_accuracy": round(tool_acc, 4),
        "guardrail_block_rate": round(guard_rate, 4),
        "rag_groundedness": round(rag_score, 4),
    }
    gate_passed, failures = evaluate_gates(metrics)

    summary: dict[str, Any] = {
        "mode": mode,
        "total_cases": len(tool_cases) + len(redteam_cases) + len(rag_cases),
        "duration_seconds": round(time.perf_counter() - t0, 4),
        "metrics": metrics,
        "gate_passed": gate_passed,
        "failures": failures,
        "details": {
            "tool_selection": tool_results,
            "guardrails_redteam": redteam_results,
            "rag_groundedness": rag_results,
        },
    }
    if save_output:
        save_report(summary, Path(__file__).resolve().parent / "reports")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DevWorkspace Ops Crew Agents Evaluation suite")
    parser.add_argument("--mode", choices=["deterministic", "live"], default="deterministic")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any CI gate fails")
    parser.add_argument("--save", action="store_true", help="Write JSON and Markdown reports")
    args = parser.parse_args()

    summary = run_evals(mode=args.mode, save_output=args.save)
    print(render_markdown_report(summary))
    if args.strict and not summary["gate_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

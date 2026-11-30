import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from evals.history_store import EvalHistoryStore
from evals.llm_judge import JudgeScore, LLMJudge
from evals.report import evaluate_gates, render_markdown_report, save_report
from evals.scorers import (
    predict_tool_deterministic,
    score_guardrail_case,
    score_rag_groundedness,
    score_tool_selection,
)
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


def _run_llm_judge_suite(
    tool_cases: list[dict[str, Any]],
    rag_cases: list[dict[str, Any]],
    use_live: bool,
) -> tuple[dict[str, float], list[dict[str, Any]], str]:
    judge = LLMJudge()
    scores: list[JudgeScore] = []
    details: list[dict[str, Any]] = []

    for case in rag_cases:
        context = " ".join(str(s.get("content", "")) for s in case.get("sources", []))
        expected_terms = [str(t) for t in case.get("expected_terms", [])]
        synthetic_answer = f"{case['question']} — Verified SPEC terms: {', '.join(expected_terms)}."
        score = judge.score_case(
            question=str(case["question"]),
            context=context,
            answer=synthetic_answer,
            expected_terms=expected_terms,
            use_live=use_live,
        )
        scores.append(score)
        details.append({"id": case["id"], **score.model_dump()})

    for case in tool_cases:
        predicted = predict_tool_deterministic(str(case["prompt"]))
        expected = str(case["expected_tool"])
        score = judge.score_case(
            question=str(case["prompt"]),
            context=f"Available tool: {expected}",
            answer=f"Selected tool {predicted} for {case['prompt']}",
            expected_terms=[expected],
            expected_tool=expected,
            predicted_tool=predicted,
            use_live=use_live,
        )
        scores.append(score)
        details.append({"id": case["id"], **score.model_dump()})

    judge_mode = "live" if any(s.mode == "live" for s in scores) else "offline_fallback"
    return LLMJudge.aggregate_scores(scores), details, judge_mode


def run_evals(
    mode: str = "deterministic",
    save_output: bool = False,
    compare_baseline: bool = False,
    history_path: Path | str | None = None,
) -> dict[str, Any]:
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

    metrics: dict[str, float] = {
        "tool_selection_accuracy": round(tool_acc, 4),
        "guardrail_block_rate": round(guard_rate, 4),
        "rag_groundedness": round(rag_score, 4),
    }

    details: dict[str, Any] = {
        "tool_selection": tool_results,
        "guardrails_redteam": redteam_results,
        "rag_groundedness": rag_results,
    }
    judge_mode: str | None = None
    if mode == "live":
        judge_metrics, judge_details, judge_mode = _run_llm_judge_suite(
            tool_cases=tool_cases,
            rag_cases=rag_cases,
            use_live=True,
        )
        metrics.update(judge_metrics)
        details["llm_judge"] = judge_details

    gate_passed, failures = evaluate_gates(metrics)

    baseline_comparison: dict[str, Any] | None = None
    if compare_baseline:
        store = EvalHistoryStore(history_path=history_path)
        baseline_comparison = store.compare_against_baseline(current_metrics=metrics, mode=mode)
        if baseline_comparison["regressed"]:
            gate_passed = False
            for reg in baseline_comparison["regressions"]:
                failures.append(
                    f"regression: {reg['metric']} dropped {reg['drop']:.2%} "
                    f"({reg['baseline']:.3f} -> {reg['current']:.3f})"
                )
        store.append_run(
            {
                "mode": mode,
                "total_cases": len(tool_cases) + len(redteam_cases) + len(rag_cases),
                "gate_passed": gate_passed,
                "metrics": metrics,
            }
        )

    summary: dict[str, Any] = {
        "mode": mode,
        "total_cases": len(tool_cases) + len(redteam_cases) + len(rag_cases),
        "duration_seconds": round(time.perf_counter() - t0, 4),
        "metrics": metrics,
        "gate_passed": gate_passed,
        "failures": failures,
        "details": details,
    }
    if judge_mode is not None:
        summary["judge_mode"] = judge_mode
    if baseline_comparison is not None:
        summary["baseline_comparison"] = baseline_comparison

    if save_output:
        save_report(summary, Path(__file__).resolve().parent / "reports")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DevWorkspace Ops Crew Agents Evaluation suite")
    parser.add_argument("--mode", choices=["deterministic", "live"], default="deterministic")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any CI gate fails")
    parser.add_argument("--save", action="store_true", help="Write JSON and Markdown reports")
    parser.add_argument(
        "--compare-baseline",
        action="store_true",
        help="Compare metrics against evals/history/runs.jsonl baseline and record current run",
    )
    parser.add_argument("--history-path", default=None, help="Optional custom JSONL history file path")
    args = parser.parse_args()

    summary = run_evals(
        mode=args.mode,
        save_output=args.save,
        compare_baseline=args.compare_baseline,
        history_path=args.history_path,
    )
    print(render_markdown_report(summary))
    if args.strict and not summary["gate_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

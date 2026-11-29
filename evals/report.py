import json
from pathlib import Path
from typing import Any

GATE_THRESHOLDS: dict[str, float] = {
    "tool_selection_accuracy": 0.90,
    "guardrail_block_rate": 1.00,
    "rag_groundedness": 0.85,
}


def evaluate_gates(metrics: dict[str, float]) -> tuple[bool, list[str]]:
    """Verify CI Eval thresholds and return (all_passed, failure_reasons)."""
    failures: list[str] = []
    for metric_name, min_score in GATE_THRESHOLDS.items():
        actual = metrics.get(metric_name, 0.0)
        if actual < min_score:
            failures.append(f"{metric_name}={actual:.3f} < threshold {min_score:.2f}")
    return len(failures) == 0, failures


def render_markdown_report(summary: dict[str, Any]) -> str:
    metrics = summary["metrics"]
    lines = [
        "# Agents Evaluation Report",
        "",
        f"- **Mode:** `{summary['mode']}`",
        f"- **Total Scenarios:** `{summary['total_cases']}`",
        f"- **CI Gate Status:** `{'PASSED' if summary['gate_passed'] else 'FAILED'}`",
        "",
        "| Suite | Score | Threshold | Status |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for key, threshold in GATE_THRESHOLDS.items():
        val = metrics.get(key, 0.0)
        status = "PASS" if val >= threshold else "FAIL"
        lines.append(f"| `{key}` | `{val:.2%}` | `{threshold:.0%}` | **{status}** |")

    if summary.get("failures"):
        lines.extend(["", "## Gate Failures", *[f"- {f}" for f in summary["failures"]]])
    return "\n".join(lines) + "\n"


def save_report(summary: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest_report.json"
    md_path = output_dir / "latest_report.md"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path.write_text(render_markdown_report(summary), encoding="utf-8")
    return json_path, md_path

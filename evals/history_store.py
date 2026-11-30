import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_HISTORY_PATH = Path(__file__).resolve().parent / "history" / "runs.jsonl"
DEFAULT_MAX_DROP = 0.05


class EvalHistoryStore:
    """Persists evaluation runs to JSONL and detects >5% metric regressions against baseline."""

    def __init__(self, history_path: Path | str | None = None) -> None:
        self.history_path = Path(history_path) if history_path else DEFAULT_HISTORY_PATH

    def append_run(self, summary: dict[str, Any]) -> dict[str, Any]:
        """Append a compact eval run record to runs.jsonl."""
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "mode": str(summary.get("mode", "deterministic")),
            "total_cases": int(summary.get("total_cases", 0)),
            "gate_passed": bool(summary.get("gate_passed", False)),
            "metrics": dict(summary.get("metrics", {})),
        }
        with self.history_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def load_runs(self, mode: str | None = None) -> list[dict[str, Any]]:
        if not self.history_path.exists():
            return []
        runs: list[dict[str, Any]] = []
        for line in self.history_path.read_text(encoding="utf-8").splitlines():
            cleaned = line.strip()
            if not cleaned:
                continue
            item = json.loads(cleaned)
            if mode is None or item.get("mode") == mode:
                runs.append(item)
        return runs

    def get_baseline(self, mode: str | None = None) -> dict[str, Any] | None:
        runs = self.load_runs(mode=mode)
        return runs[-1] if runs else None

    def compare_against_baseline(
        self,
        current_metrics: dict[str, float],
        baseline_metrics: dict[str, float] | None = None,
        mode: str | None = None,
        max_drop: float = DEFAULT_MAX_DROP,
    ) -> dict[str, Any]:
        """Compare current metrics to baseline; flag regression if any metric drops >5%."""
        resolved_baseline = baseline_metrics
        if resolved_baseline is None:
            latest = self.get_baseline(mode=mode)
            if latest is None:
                return {
                    "has_baseline": False,
                    "regressed": False,
                    "max_drop_threshold": max_drop,
                    "regressions": [],
                    "deltas": {},
                }
            resolved_baseline = dict(latest.get("metrics", {}))

        deltas: dict[str, float] = {}
        regressions: list[dict[str, Any]] = []
        for metric_name, base_val in resolved_baseline.items():
            if metric_name not in current_metrics:
                continue
            curr_val = float(current_metrics[metric_name])
            base_float = float(base_val)
            delta = round(curr_val - base_float, 4)
            drop = round(base_float - curr_val, 6)
            deltas[metric_name] = delta
            if drop > max_drop:
                regressions.append(
                    {
                        "metric": metric_name,
                        "baseline": round(base_float, 4),
                        "current": round(curr_val, 4),
                        "drop": round(drop, 4),
                    }
                )

        return {
            "has_baseline": True,
            "regressed": len(regressions) > 0,
            "max_drop_threshold": max_drop,
            "regressions": regressions,
            "deltas": deltas,
        }

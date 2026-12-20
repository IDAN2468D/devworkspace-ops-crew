"""Phase 10.3 Live Service Catalog & Production-Readiness Scorecards (10 microservices)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

try:
    from shared.schemas_phase10 import ServiceScorecard  # type: ignore[import-not-found]
except ImportError:

    class ServiceScorecard(BaseModel):  # type: ignore[no-redef]
        service_name: str
        tier: Literal["Gold", "Silver", "Bronze", "NeedsAction"]
        score: int = Field(ge=0, le=100)
        max_file_loc: int
        open_cves: int
        test_pass_rate: float
        spec_drift_count: int
        dora_deploy_freq_weekly: float


TIER_RANK: dict[str, int] = {"NeedsAction": 0, "Bronze": 1, "Silver": 2, "Gold": 3}


@dataclass(frozen=True)
class ServiceEntry:
    service_name: str
    directory: str
    port: int
    owner: str = "platform-team"
    repo: str = "devworkspace-ops-crew"


MICROSERVICES: tuple[ServiceEntry, ...] = (
    ServiceEntry("api-gateway", "api_gateway", 8000),
    ServiceEntry("auth-service", "auth_service", 8001),
    ServiceEntry("hitl-service", "hitl_service", 8002),
    ServiceEntry("rag-service", "rag_service", 8003),
    ServiceEntry("ops-agent-service", "ops_agent_service", 8004),
    ServiceEntry("search-service", "search_service", 8005),
    ServiceEntry("scheduler-service", "scheduler_service", 8006),
    ServiceEntry("notification-service", "notification_service", 8007),
    ServiceEntry("mcp-server-service", "mcp_server_service", 8008),
    ServiceEntry("audit-service", "audit_service", 8009),
)
_ENTRY_BY_KEY: dict[str, ServiceEntry] = {k: e for e in MICROSERVICES for k in (e.service_name, e.directory)}


def resolve_service_entry(service_name: str) -> ServiceEntry:
    key = (service_name or "").strip().lower()
    if key not in _ENTRY_BY_KEY:
        raise ValueError(f"Unknown service '{service_name}'. Expected one of: {[s.service_name for s in MICROSERVICES]}")
    return _ENTRY_BY_KEY[key]


def scan_service_max_loc(service_dir: Path) -> int:
    """Scan all Python files under `service_dir` and return the highest line count."""
    if not service_dir.exists() or not service_dir.is_dir():
        return 0
    max_loc = 0
    for py_file in service_dir.rglob("*.py"):
        if "__pycache__" in py_file.parts:
            continue
        try:
            max_loc = max(max_loc, len(py_file.read_text(encoding="utf-8", errors="ignore").splitlines()))
        except OSError:
            continue
    return max_loc


def compute_scorecard(
    service_name: str,
    *,
    max_file_loc: int = 160,
    open_cves: int = 0,
    test_pass_rate: float = 1.0,
    spec_drift_count: int = 0,
    dora_deploy_freq_weekly: float = 4.0,
) -> ServiceScorecard:
    """Compute a 0..100 readiness score and Gold/Silver/Bronze/NeedsAction tier."""
    rate = max(0.0, min(1.0, float(test_pass_rate)))
    score = 100
    if max_file_loc > 200:
        score -= min(30, 10 + (max_file_loc - 200) // 10)
    if open_cves > 0:
        score -= min(35, open_cves * 12)
    if rate < 1.0:
        score -= int(round((1.0 - rate) * 35))
    if spec_drift_count > 0:
        score -= min(20, spec_drift_count * 7)
    score -= 10 if dora_deploy_freq_weekly < 1.0 else (5 if dora_deploy_freq_weekly < 2.0 else 0)

    bounded = max(0, min(100, score))
    tier: Literal["Gold", "Silver", "Bronze", "NeedsAction"] = (
        "Gold" if bounded >= 85 else ("Silver" if bounded >= 70 else ("Bronze" if bounded >= 50 else "NeedsAction"))
    )
    return ServiceScorecard(
        service_name=service_name,
        tier=tier,
        score=bounded,
        max_file_loc=max_file_loc,
        open_cves=open_cves,
        test_pass_rate=rate,
        spec_drift_count=spec_drift_count,
        dora_deploy_freq_weekly=float(dora_deploy_freq_weekly),
    )


def suggest_remediation(scorecard: ServiceScorecard, *, previous_tier: str | None = None) -> dict[str, Any] | None:
    """Return a remediation task proposal when tier drops or falls to Bronze/NeedsAction."""
    dropped = previous_tier is not None and TIER_RANK.get(scorecard.tier, 0) < TIER_RANK.get(previous_tier, 0)
    if not dropped and scorecard.tier in ("Gold", "Silver"):
        return None
    actions: list[str] = []
    if scorecard.max_file_loc > 200:
        actions.append(f"Refactor files exceeding 200 LOC (current max: {scorecard.max_file_loc})")
    if scorecard.open_cves > 0:
        actions.append(f"Patch {scorecard.open_cves} open CVE(s) and update dependencies")
    if scorecard.test_pass_rate < 0.95:
        actions.append(f"Raise test pass rate from {scorecard.test_pass_rate:.0%} to >=95%")
    if scorecard.spec_drift_count > 0:
        actions.append(f"Resolve {scorecard.spec_drift_count} SPEC drift item(s)")
    if scorecard.dora_deploy_freq_weekly < 2.0:
        actions.append("Increase weekly DORA deployment cadence to >=2/week")
    return {
        "service_name": scorecard.service_name,
        "previous_tier": previous_tier,
        "current_tier": scorecard.tier,
        "score": scorecard.score,
        "tier_dropped": dropped,
        "priority": "P0" if scorecard.tier == "NeedsAction" else "P1",
        "hitl_action_type": "todoist_task_create",
        "recommended_actions": actions or ["Review service health telemetry and restore Gold readiness"],
    }


class ServiceCatalog:
    """In-memory live Service Catalog tracking metrics, scorecards, and tier regressions."""

    def __init__(self, *, repo_root: Path | str | None = None) -> None:
        self.repo_root = Path(repo_root) if repo_root is not None else None
        self._metrics: dict[str, dict[str, Any]] = {}
        self._last_tiers: dict[str, str] = {}
        self.gameday_scorecards: dict[str, dict[str, Any]] = {}

    def record_gameday_scorecard(self, service_name: str, scorecard: Any) -> None:
        entry = resolve_service_entry(service_name)
        data = scorecard.model_dump(mode="json") if hasattr(scorecard, "model_dump") else dict(scorecard)
        self.gameday_scorecards[entry.service_name] = data
        self._metrics.setdefault(entry.service_name, {})["gameday_resilience_score"] = int(data.get("resilience_score", 0))

    def update_metrics(self, service_name: str, **metrics: Any) -> None:
        entry = resolve_service_entry(service_name)
        self._metrics.setdefault(entry.service_name, {}).update(metrics)

    def get_scorecard(
        self, service_name: str, *, metrics: dict[str, Any] | None = None, repo_root: Path | str | None = None
    ) -> ServiceScorecard:
        entry = resolve_service_entry(service_name)
        merged = {k: v for k, v in {**self._metrics.get(entry.service_name, {}), **(metrics or {})}.items() if k != "gameday_resilience_score"}
        root = Path(repo_root) if repo_root is not None else self.repo_root
        if "max_file_loc" not in merged and root is not None:
            merged["max_file_loc"] = scan_service_max_loc(root / "services" / entry.directory)
        return compute_scorecard(entry.service_name, **merged)

    def evaluate_with_remediation(
        self, service_name: str, *, metrics: dict[str, Any] | None = None, repo_root: Path | str | None = None
    ) -> tuple[ServiceScorecard, dict[str, Any] | None]:
        entry = resolve_service_entry(service_name)
        prev_tier = self._last_tiers.get(entry.service_name)
        card = self.get_scorecard(entry.service_name, metrics=metrics, repo_root=repo_root)
        self._last_tiers[entry.service_name] = card.tier
        return card, suggest_remediation(card, previous_tier=prev_tier)

    def list_scorecards(self, *, repo_root: Path | str | None = None) -> list[ServiceScorecard]:
        return [self.get_scorecard(s.service_name, repo_root=repo_root) for s in MICROSERVICES]


service_catalog = ServiceCatalog()

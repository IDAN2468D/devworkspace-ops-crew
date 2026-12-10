"""Event-driven CI Self-Healer consuming webhook.github.received and emitting ci.diagnosis.ready."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field

from services.ops_agent_service.sandbox_runner import (
    SandboxRunner,
    build_pr_verification_comment,
)
from shared.events import (
    TOPIC_CI_SANDBOX_VERIFIED,
    TOPIC_WEBHOOK_GITHUB_RECEIVED,
    KafkaEventBus,
)
from shared.observability import InMemoryMetricsRegistry
from shared.schemas import DomainEvent
from shared.schemas_phase10 import SandboxRunResult

logger = logging.getLogger(__name__)
TOPIC_CI_DIAGNOSIS_READY = "ci.diagnosis.ready"

GitHubContextFetcher = Callable[[str, Any, str], Awaitable[dict[str, str]]]
SpecLookupFetcher = Callable[[str], Awaitable[list[dict[str, Any]]]]
_FAILURE_LINE_RE = re.compile(
    r"(FAILED|AssertionError|ImportError|ModuleNotFoundError|TypeError|SyntaxError|ERROR)[^\n]*",
    re.IGNORECASE,
)


class CIDiagnosis(BaseModel):
    action_id: str = Field(default_factory=lambda: f"ci_{uuid4().hex[:8]}")
    repository: str
    workflow_name: str
    run_id: str
    branch: str = "main"
    root_cause: str
    patch_suggestion: str
    related_specs: list[dict[str, Any]] = Field(default_factory=list)
    logs_excerpt: str = ""
    sandbox_result: SandboxRunResult | None = None
    pr_verification_comment: str = ""


def is_workflow_run_failure(payload: dict[str, Any]) -> bool:
    """Return True only for GitHub workflow_run events with conclusion == 'failure'."""
    event_type = str(payload.get("event_type") or payload.get("github_event") or "").lower()
    if event_type != "workflow_run":
        return False
    details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    wf = payload.get("workflow_run") if isinstance(payload.get("workflow_run"), dict) else {}
    conclusion = str(payload.get("conclusion") or details.get("conclusion") or wf.get("conclusion") or "").lower()
    return conclusion == "failure"


def _extract_run_metadata(payload: dict[str, Any]) -> tuple[str, str, str, str]:
    details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    wf = payload.get("workflow_run") if isinstance(payload.get("workflow_run"), dict) else {}
    raw_repo = payload.get("repository")
    repo = str(raw_repo.get("full_name") if isinstance(raw_repo, dict) else raw_repo or "unknown/repo")
    workflow_name = str(payload.get("workflow_name") or details.get("workflow_name") or wf.get("name") or "CI")
    run_id = str(payload.get("run_id") or details.get("run_id") or wf.get("id") or "0")
    branch = str(payload.get("branch") or details.get("head_branch") or wf.get("head_branch") or "main")
    return repo, workflow_name, run_id, branch


async def default_fetch_github_context(
    repository: str, run_id: Any, branch: str, *, github_token: str = "", dry_run: bool = False
) -> dict[str, str]:
    """Fetch failing job logs & PR diff from GitHub API (with deterministic dry_run fallback)."""
    if dry_run or not github_token:
        return {
            "logs": f"FAILED tests/test_api.py::test_health - AssertionError: expected 200 on {repository} ({branch}#{run_id})",
            "pr_diff": "--- a/services/api.py\n+++ b/services/api.py\n@@ -10,1 +10,1 @@\n-return 200\n+return 500",
        }
    headers = {"Authorization": f"Bearer {github_token}", "Accept": "application/vnd.github+json"}
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"https://api.github.com/repos/{repository}/actions/runs/{run_id}/jobs", headers=headers)
            resp.raise_for_status()
            failed = [j.get("name", "job") for j in (resp.json().get("jobs") or []) if j.get("conclusion") == "failure"]
            return {"logs": f"Failed jobs: {', '.join(failed) or 'unknown'}", "pr_diff": ""}
    except Exception as exc:
        logger.warning("GitHub context fetch failed for %s#%s: %s", repository, run_id, exc)
        return {"logs": f"GitHub log fetch error: {exc}", "pr_diff": ""}


async def default_lookup_specs(query: str, search_service_url: str, *, dry_run: bool = False) -> list[dict[str, Any]]:
    """Query search-service for related SPEC documentation."""
    if dry_run or not search_service_url:
        return [{"doc_id": "spec-ci-001", "title": "CI & API Health Contract", "score": 0.94}]
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{search_service_url.rstrip('/')}/api/v1/search/specs", params={"q": query[:200], "size": 3})
            resp.raise_for_status()
            return list(resp.json().get("hits") or [])[:3]
    except Exception as exc:
        logger.warning("SPEC lookup failed in ci_healer: %s", exc)
        return []


def synthesize_diagnosis(
    *, repository: str, workflow_name: str, run_id: str, branch: str, logs: str, pr_diff: str, related_specs: list[dict[str, Any]]
) -> CIDiagnosis:
    """Produce a deterministic Root Cause summary and concrete patch suggestion."""
    match = _FAILURE_LINE_RE.search(logs)
    failure_line = match.group(0).strip() if match else (logs[:180] or "Workflow job failed")
    spec_titles = ", ".join(str(s.get("title") or s.get("doc_id") or "") for s in related_specs if s)
    spec_note = f" (SPEC refs: {spec_titles})" if spec_titles else ""
    patch = (
        f"Revert/fix regression identified in diff:\n{pr_diff[:300]}"
        if pr_diff
        else f"Investigate '{failure_line}' and add regression guard test before re-running CI."
    )
    return CIDiagnosis(
        repository=repository, workflow_name=workflow_name, run_id=run_id, branch=branch,
        root_cause=f"{workflow_name} failed on {repository}@{branch}: {failure_line}{spec_note}",
        patch_suggestion=patch, related_specs=related_specs, logs_excerpt=logs[:400],
    )


class CISelfHealer:
    """Kafka processor turning failed GitHub workflow runs into sandbox-verified ci.diagnosis.ready events."""

    def __init__(
        self, event_bus: KafkaEventBus, *, metrics_registry: InMemoryMetricsRegistry | None = None,
        service_name: str = "ops-agent-service", search_service_url: str | None = None,
        github_token: str | None = None, github_fetcher: GitHubContextFetcher | None = None,
        spec_fetcher: SpecLookupFetcher | None = None, sandbox_runner: SandboxRunner | None = None,
        dry_run: bool = False,
    ) -> None:
        self.event_bus = event_bus
        self.metrics_registry = metrics_registry
        self.service_name = service_name
        self.search_service_url = search_service_url or os.getenv("SEARCH_SERVICE_URL", "http://search-service:8005")
        self.github_token = github_token if github_token is not None else os.getenv("GITHUB_TOKEN", "")
        self._github_fetcher = github_fetcher
        self._spec_fetcher = spec_fetcher
        self.sandbox_runner = sandbox_runner or SandboxRunner(backend="mock" if dry_run else None)
        self.dry_run = dry_run
        self.diagnoses_count = 0

    async def handle_event(self, topic: str, event: DomainEvent) -> CIDiagnosis | None:
        if topic != TOPIC_WEBHOOK_GITHUB_RECEIVED and event.event_type != TOPIC_WEBHOOK_GITHUB_RECEIVED:
            return None
        if not is_workflow_run_failure(event.payload):
            return None

        repo, workflow_name, run_id, branch = _extract_run_metadata(event.payload)
        gh_ctx = (
            await self._github_fetcher(repo, run_id, branch)
            if self._github_fetcher is not None
            else await default_fetch_github_context(repo, run_id, branch, github_token=self.github_token, dry_run=self.dry_run)
        )
        logs, pr_diff = str(gh_ctx.get("logs") or ""), str(gh_ctx.get("pr_diff") or "")
        specs = (
            await self._spec_fetcher(logs or workflow_name)
            if self._spec_fetcher is not None
            else await default_lookup_specs(logs or workflow_name, self.search_service_url, dry_run=self.dry_run)
        )
        diagnosis = synthesize_diagnosis(
            repository=repo, workflow_name=workflow_name, run_id=run_id, branch=branch, logs=logs, pr_diff=pr_diff, related_specs=specs
        )
        sbx = await self.sandbox_runner.run_patch_verification(repo=repo, patch_diff=diagnosis.patch_suggestion)
        diagnosis.sandbox_result = sbx
        diagnosis.pr_verification_comment = build_pr_verification_comment(sbx)
        await self.event_bus.publish(
            topic=TOPIC_CI_SANDBOX_VERIFIED, event_type=TOPIC_CI_SANDBOX_VERIFIED,
            key=sbx.run_id, payload=sbx.model_dump(mode="json"),
        )
        self.diagnoses_count += 1
        if self.metrics_registry is not None:
            self.metrics_registry.inc_counter(
                "ci_healer_diagnoses_total", "Total number of CI failures diagnosed by the event-driven CI Self-Healer.",
                {"service": self.service_name, "repository": repo, "status": "diagnosed"}, 1.0,
            )
        await self.event_bus.publish(
            topic=TOPIC_CI_DIAGNOSIS_READY, event_type=TOPIC_CI_DIAGNOSIS_READY,
            key=diagnosis.action_id, payload=diagnosis.model_dump(mode="json"),
        )
        return diagnosis

    def subscribe(self) -> None:
        self.event_bus.subscribe_local([TOPIC_WEBHOOK_GITHUB_RECEIVED], self.handle_event)

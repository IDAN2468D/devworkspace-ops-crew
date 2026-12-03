from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field

from evals.llm_judge import LLMJudge
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.schemas import AgentRunTrace
from shared.tracing import inject_trace_headers

DEFAULT_DATASETS_DIR = Path(__file__).resolve().parents[2] / "evals" / "datasets"


class CounterfactualCompareRequest(BaseModel):
    trace_id: str
    mode: str = Field(default="dry_run", pattern="^(dry_run|live)$")
    override_model: str | None = None
    override_prompt: str | None = None
    override_prompt_version: str | None = None
    override_reranker: str | None = None
    use_live_judge: bool = False


def is_eval_candidate_event(event_type: str, payload: dict[str, Any]) -> str | None:
    """Return candidate reason if an audit event signals HITL rejection or guardrail block."""
    if event_type == "guardrail.blocked":
        return "guardrail_blocked"
    if event_type == "hitl.action.decided" and str(payload.get("status", "")).lower() == "rejected":
        return "hitl_rejected"
    return None


def is_eval_candidate_run(run: AgentRunTrace) -> str | None:
    """Return candidate reason if an AgentRunTrace was blocked or rejected."""
    if run.guardrail_blocked or run.status == "blocked":
        return "guardrail_blocked"
    if run.status == "rejected":
        return "hitl_rejected"
    return None


def write_eval_record_to_dataset(
    exported: dict[str, Any],
    datasets_dir: Path | str | None = None,
) -> Path:
    """Append a JSONL eval record to evals/datasets/<dataset>, avoiding duplicate IDs."""
    base_dir = Path(datasets_dir) if datasets_dir is not None else DEFAULT_DATASETS_DIR
    base_dir.mkdir(parents=True, exist_ok=True)
    target = base_dir / str(exported["dataset"])
    record_id = str(exported["record"].get("id", ""))
    existing_ids: set[str] = set()
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            cleaned = line.strip()
            if not cleaned:
                continue
            try:
                existing_ids.add(str(json.loads(cleaned).get("id", "")))
            except json.JSONDecodeError:
                continue
    if not record_id or record_id not in existing_ids:
        with target.open("a", encoding="utf-8") as fh:
            fh.write(str(exported["jsonl_line"]) + "\n")
    return target


def _simulate_counterfactual(
    run: AgentRunTrace,
    req: CounterfactualCompareRequest,
    prompt_used: str,
) -> tuple[str, float, float]:
    """Produce deterministic dry-run counterfactual output, latency_ms, and cost_usd."""
    tags: list[str] = []
    if req.override_model:
        tags.append(f"model={req.override_model}")
    if req.override_prompt_version:
        tags.append(f"prompt_v={req.override_prompt_version}")
    if req.override_reranker:
        tags.append(f"reranker={req.override_reranker}")
    if not tags and prompt_used == run.prompt:
        return run.output, run.latency_ms, run.cost_usd
    tag_str = f" {' '.join(tags)}" if tags else ""
    new_output = f"[counterfactual{tag_str}] {run.output}".strip()
    latency_factor = 0.85 if req.override_model and "flash" in req.override_model.lower() else 1.0
    cost_factor = 0.7 if req.override_model and "flash" in req.override_model.lower() else 1.0
    return (
        new_output,
        round(max(1.0, run.latency_ms * latency_factor), 2),
        round(max(0.0, run.cost_usd * cost_factor), 6),
    )


async def replay_and_compare(
    *,
    store: Any,
    tenant_id: str,
    request: CounterfactualCompareRequest,
    ops_agent_service_url: str,
    compute_diff_fn: Any,
    timeout_seconds: float = 60.0,
) -> dict[str, Any]:
    """Re-run a trace with overrides and compare original vs new via LLMJudge."""
    events, runs = await store.get_trace_timeline(tenant_id, request.trace_id)
    if not runs:
        raise HTTPException(status_code=404, detail=f"Trace '{request.trace_id}' has no agent runs")
    run: AgentRunTrace = runs[-1]
    prompt_used = request.override_prompt if request.override_prompt is not None else run.prompt

    if request.mode == "dry_run":
        new_output, new_latency_ms, new_cost_usd = _simulate_counterfactual(run, request, prompt_used)
    else:
        corr_id = get_correlation_id() or run.trace_id or uuid4().hex
        headers = inject_trace_headers({CORRELATION_ID_HEADER: corr_id, "X-Tenant-ID": tenant_id})
        payload: dict[str, Any] = {
            "prompt": prompt_used,
            "session_id": f"compare:{run.run_id}",
            "auto_approve": False,
            "source": "audit_replay_compare",
            "override_model": request.override_model,
            "override_prompt_version": request.override_prompt_version,
            "override_reranker": request.override_reranker,
        }
        url = f"{ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Failed to reach ops-agent-service: {exc}") from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=f"ops-agent-service failed: {resp.text}")
        body = resp.json()
        tel = body.get("telemetry") if isinstance(body.get("telemetry"), dict) else {}
        new_output = str(body.get("supervisor_output") or "")
        new_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        new_cost_usd = float(tel.get("estimated_cost_usd", body.get("cost_usd", run.cost_usd)) or 0.0)

    context_parts = [run.prompt, run.output, *run.tool_calls]
    context_parts.extend(str(e.payload.get("summary", "")) for e in events if isinstance(e.payload, dict))
    context = " ".join(p for p in context_parts if p)

    judge = LLMJudge()
    orig_score = judge.score_case(
        question=run.prompt, context=context, answer=run.output, use_live=request.use_live_judge
    )
    new_score = judge.score_case(
        question=prompt_used, context=context, answer=new_output, use_live=request.use_live_judge
    )

    return {
        "trace_id": run.trace_id,
        "run_id": run.run_id,
        "tenant_id": run.tenant_id,
        "mode": request.mode,
        "overrides": {
            "override_model": request.override_model,
            "override_prompt": request.override_prompt,
            "override_prompt_version": request.override_prompt_version,
            "override_reranker": request.override_reranker,
        },
        "original": {
            "output": run.output,
            "latency_ms": round(run.latency_ms, 2),
            "token_cost_usd": round(run.cost_usd, 6),
            "groundedness_score": orig_score.faithfulness,
            "judge": orig_score.model_dump(),
        },
        "replayed": {
            "output": new_output,
            "latency_ms": round(new_latency_ms, 2),
            "token_cost_usd": round(new_cost_usd, 6),
            "groundedness_score": new_score.faithfulness,
            "judge": new_score.model_dump(),
        },
        "deltas": {
            "latency_ms": round(new_latency_ms - run.latency_ms, 2),
            "token_cost_usd": round(new_cost_usd - run.cost_usd, 6),
            "groundedness_score": round(new_score.faithfulness - orig_score.faithfulness, 4),
        },
        "diff": compute_diff_fn(run.output, new_output),
        "changed": new_output != run.output,
    }

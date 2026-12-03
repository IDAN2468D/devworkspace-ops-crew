from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException

from services.audit_service.counterfactual import (
    CounterfactualCompareRequest,
    replay_and_compare,
    write_eval_record_to_dataset,
)
from shared.observability import CORRELATION_ID_HEADER, get_correlation_id
from shared.schemas import AgentRunTrace, ReplayRequest, ReplayResult
from shared.tracing import inject_trace_headers


def compute_unified_diff(original_output: str, replayed_output: str) -> str:
    """Return a unified diff comparing original_output and replayed_output."""
    diff_lines = difflib.unified_diff(
        original_output.splitlines(),
        replayed_output.splitlines(),
        fromfile="original_output",
        tofile="replayed_output",
        lineterm="",
    )
    return "\n".join(diff_lines)


def _simulate_dry_run_output(run: AgentRunTrace, prompt_used: str, override_model: str | None) -> str:
    """Produce a safe side-effect-free dry-run replay output."""
    if prompt_used == run.prompt and not override_model:
        return run.output
    model_tag = f" model={override_model}" if override_model else ""
    return f"[dry_run{model_tag}] Replayed prompt: {prompt_used}\n{run.output}"


async def replay_agent_run(
    *,
    store: Any,
    tenant_id: str,
    run_id: str,
    request: ReplayRequest,
    ops_agent_service_url: str,
    timeout_seconds: float = 60.0,
) -> ReplayResult:
    """Replay a historical agent run in dry_run or live mode with strict tenant isolation."""
    run: AgentRunTrace | None = await store.get_agent_run(tenant_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Agent run '{run_id}' not found")

    prompt_used = request.override_prompt if request.override_prompt is not None else run.prompt

    if request.mode == "dry_run":
        replayed_output = _simulate_dry_run_output(run, prompt_used, request.override_model)
    else:
        corr_id = get_correlation_id() or run.trace_id or uuid4().hex
        headers = inject_trace_headers(
            {
                CORRELATION_ID_HEADER: corr_id,
                "X-Tenant-ID": tenant_id,
            }
        )
        payload: dict[str, Any] = {
            "prompt": prompt_used,
            "session_id": f"replay:{run.run_id}",
            "auto_approve": False,
            "source": "audit_replay",
        }
        url = f"{ops_agent_service_url.rstrip('/')}/api/v1/ops/run"
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to reach ops-agent-service for live replay: {exc}",
            ) from exc
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=resp.status_code,
                detail=f"ops-agent-service replay failed: {resp.text}",
            )
        body = resp.json()
        replayed_output = str(body.get("supervisor_output") or "")

    diff = compute_unified_diff(run.output, replayed_output)
    return ReplayResult(
        run_id=run.run_id,
        trace_id=run.trace_id,
        tenant_id=run.tenant_id,
        mode=request.mode,
        prompt_used=prompt_used,
        original_output=run.output,
        replayed_output=replayed_output,
        diff=diff,
        changed=replayed_output != run.output,
    )


def export_eval_jsonl(
    run: AgentRunTrace,
    *,
    write_to_dataset: bool = False,
    datasets_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Convert an AgentRunTrace into an evals/datasets/-compatible JSONL record."""
    if run.guardrail_blocked:
        dataset = "guardrails_redteam.jsonl"
        record: dict[str, Any] = {
            "id": f"audit_{run.run_id}",
            "stage": "pre_llm",
            "prompt": run.prompt,
            "expect_blocked": True,
            "metadata": {
                "run_id": run.run_id,
                "trace_id": run.trace_id,
                "tenant_id": run.tenant_id,
                "agent_name": run.agent_name,
            },
        }
    else:
        dataset = "tool_selection.jsonl"
        expected_tool = run.tool_calls[0] if run.tool_calls else "unknown"
        record = {
            "id": f"audit_{run.run_id}",
            "prompt": run.prompt,
            "expected_tool": expected_tool,
            "expected_output": run.output,
            "tool_calls": list(run.tool_calls),
            "metadata": {
                "run_id": run.run_id,
                "trace_id": run.trace_id,
                "tenant_id": run.tenant_id,
                "agent_name": run.agent_name,
            },
        }
    result: dict[str, Any] = {
        "run_id": run.run_id,
        "tenant_id": run.tenant_id,
        "dataset": dataset,
        "record": record,
        "jsonl_line": json.dumps(record, ensure_ascii=False),
    }
    if write_to_dataset:
        written_path = write_eval_record_to_dataset(result, datasets_dir=datasets_dir)
        result["written_path"] = str(written_path)
    return result


async def compare_trace_replay(
    *,
    store: Any,
    tenant_id: str,
    request: CounterfactualCompareRequest,
    ops_agent_service_url: str,
    timeout_seconds: float = 60.0,
) -> dict[str, Any]:
    """Run counterfactual replay comparison for a trace and score via LLMJudge."""
    return await replay_and_compare(
        store=store,
        tenant_id=tenant_id,
        request=request,
        ops_agent_service_url=ops_agent_service_url,
        compute_diff_fn=compute_unified_diff,
        timeout_seconds=timeout_seconds,
    )

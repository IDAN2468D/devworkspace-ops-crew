"""Phase 9.3 Self-Improving HITL Feedback Loop (Reject/Edit -> Replay -> Distillation)."""

from __future__ import annotations

import logging
from typing import Any, Literal
from uuid import uuid4

from fastapi import HTTPException

from services.audit_service.counterfactual import CounterfactualCompareRequest
from services.audit_service.replay import compare_trace_replay
from shared.events import TOPIC_HITL_ACTION_DECIDED, TOPIC_HITL_FEEDBACK_DISTILLED, KafkaEventBus
from shared.schemas import DomainEvent
from shared.schemas_phase9 import HitlFeedbackDistillation

logger = logging.getLogger(__name__)


def should_distill_hitl_event(
    event_type: str, payload: dict[str, Any]
) -> Literal["rejected", "edited"] | None:
    """Return 'rejected' or 'edited' when event warrants learning; None for plain approved."""
    if event_type not in (TOPIC_HITL_ACTION_DECIDED, "hitl.action.edited"):
        return None
    decision = str(payload.get("decision") or payload.get("status") or "").strip().lower()
    edited = bool(
        payload.get("edited") or payload.get("was_edited") or str(payload.get("edited_via") or "").strip()
    )
    if decision == "rejected":
        return "rejected"
    if edited or event_type == "hitl.action.edited":
        return "edited"
    return None


def _distill_rule(
    agent_name: str, decision: Literal["rejected", "edited"], payload: dict[str, Any], replay: dict[str, Any]
) -> tuple[str, str]:
    """Derive a concise user_reason and actionable proposed_rule from HITL feedback."""
    user_reason = str(
        payload.get("decision_note")
        or payload.get("user_reason")
        or payload.get("reason")
        or payload.get("note")
        or payload.get("edited_summary")
        or f"User {decision} proposed action"
    ).strip()
    action_type = str(payload.get("action_type") or "ops_action").strip()
    replay_hint = " (counterfactual replay diverged)" if replay.get("changed") else ""
    proposed_rule = (
        f"Before proposing `{action_type}` in {agent_name}, enforce human {decision} feedback: "
        f"{user_reason}{replay_hint}."
    )
    return user_reason, proposed_rule


class HitlFeedbackLoop:
    """Consumes `hitl.action.decided`, flags eval candidates, runs replay, publishes distilled rules."""

    def __init__(
        self, *, store: Any, event_bus: KafkaEventBus, ops_agent_service_url: str = "http://ops-agent-service:8004"
    ) -> None:
        self.store = store
        self.event_bus = event_bus
        self.ops_agent_service_url = ops_agent_service_url

    async def _flag_eval_candidate(
        self, *, tenant_id: str, trace_id: str, action_id: str, reason: str
    ) -> str:
        """Mark eval_candidate=True in MongoDB 7 or InMemoryAuditStore fallback."""
        eval_candidate_id = f"evalcand_{action_id}"
        if hasattr(self.store, "eval_candidates"):
            if trace_id:
                self.store._flagged_traces[(tenant_id, trace_id)] = reason
            matched = False
            for run in getattr(self.store, "agent_runs", {}).values():
                if run.tenant_id == tenant_id and trace_id and run.trace_id == trace_id:
                    self.store.eval_candidates[run.run_id] = {
                        "run_id": run.run_id, "trace_id": run.trace_id, "tenant_id": run.tenant_id,
                        "action_id": action_id, "eval_candidate_id": eval_candidate_id,
                        "eval_candidate": True, "reason": reason,
                    }
                    matched = True
            if not matched:
                self.store.eval_candidates[eval_candidate_id] = {
                    "run_id": eval_candidate_id, "trace_id": trace_id, "tenant_id": tenant_id,
                    "action_id": action_id, "eval_candidate_id": eval_candidate_id,
                    "eval_candidate": True, "reason": reason,
                }
            return eval_candidate_id

        update_doc = {
            "$set": {
                "eval_candidate": True, "eval_candidate_reason": reason, "eval_candidate_id": eval_candidate_id
            }
        }
        if (runs_col := getattr(self.store, "_runs", None)) is not None and trace_id:
            await runs_col.update_many({"tenant_id": tenant_id, "trace_id": trace_id}, update_doc)
        if (events_col := getattr(self.store, "_events", None)) is not None:
            await events_col.update_many({"tenant_id": tenant_id, "payload.action_id": action_id}, update_doc)
        return eval_candidate_id

    async def _run_counterfactual_replay(
        self, *, tenant_id: str, trace_id: str, user_reason: str
    ) -> dict[str, Any]:
        """Run dry-run Counterfactual Replay; fall back cleanly if no trace run exists yet."""
        if trace_id:
            req = CounterfactualCompareRequest(
                trace_id=trace_id, mode="dry_run", override_prompt_version=f"hitl_feedback:{user_reason[:40]}"
            )
            try:
                return await compare_trace_replay(
                    store=self.store, tenant_id=tenant_id, request=req,
                    ops_agent_service_url=self.ops_agent_service_url,
                )
            except HTTPException:
                logger.info("No agent_run for trace_id=%s; using fallback counterfactual diff", trace_id)
        return {
            "trace_id": trace_id, "mode": "dry_run", "changed": True,
            "diff": f"- original_action\n+ hitl_feedback: {user_reason}",
            "deltas": {"groundedness_score": 0.0},
        }

    async def process_hitl_decision(
        self, topic: str, event: DomainEvent | dict[str, Any]
    ) -> HitlFeedbackDistillation | None:
        """Process a `hitl.action.decided` event and emit `hitl.feedback.distilled` on reject/edit."""
        raw = event.model_dump(mode="python") if isinstance(event, DomainEvent) else dict(event)
        payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw
        event_type = str(raw.get("event_type") or topic)
        decision_kind = should_distill_hitl_event(event_type, payload)
        if decision_kind is None:
            return None

        tenant_id = str(raw.get("tenant_id") or payload.get("tenant_id") or "default").strip() or "default"
        trace_id = str(raw.get("trace_id") or payload.get("trace_id") or "").strip()
        action_id = str(payload.get("action_id") or f"act_{uuid4().hex[:10]}")
        agent_name = str(payload.get("agent_name") or "OpsSupervisor")

        eval_candidate_id = await self._flag_eval_candidate(
            tenant_id=tenant_id, trace_id=trace_id, action_id=action_id, reason=f"hitl_{decision_kind}"
        )
        prelim_reason = str(payload.get("decision_note") or payload.get("reason") or decision_kind)
        replay = await self._run_counterfactual_replay(
            tenant_id=tenant_id, trace_id=trace_id, user_reason=prelim_reason
        )
        user_reason, proposed_rule = _distill_rule(agent_name, decision_kind, payload, replay)
        distillation = HitlFeedbackDistillation(
            action_id=action_id, agent_name=agent_name, decision=decision_kind,
            user_reason=user_reason, proposed_rule=proposed_rule,
            eval_candidate_id=eval_candidate_id, requires_hitl_approval=True,
        )
        await self.event_bus.publish(
            TOPIC_HITL_FEEDBACK_DISTILLED,
            TOPIC_HITL_FEEDBACK_DISTILLED,
            {
                **distillation.model_dump(mode="json"),
                "tenant_id": tenant_id, "trace_id": trace_id, "counterfactual_replay": replay,
            },
            key=action_id,
        )
        return distillation

"""Event dispatch and shared runtime state for notification_service."""

from __future__ import annotations

import logging
import sys
from typing import Any

from services.notification_service.channels import NotificationDispatcher
from services.notification_service.config import get_notification_settings
from services.notification_service.services.hitl_bridge import (  # noqa: F401
    _forward_decision_to_hitl,
    _forward_edit_to_hitl,
    _notify_decision_artifacts,
    _parse_decision_token,
)
from services.notification_service.telegram_ui import format_hitl_card, format_scheduler_card
from shared.events import (
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    KafkaEventBus,
)
from shared.events_topics import TOPIC_IL_DEALS_HOT_DIGEST, TOPIC_IL_DEALS_PRICE_DROP
from shared.events_topics_phase45_oref import PHASE45_OREF_TOPICS
from shared.schemas import DomainEvent

logger = logging.getLogger(__name__)
TOPIC_CI_DIAGNOSIS_READY = "ci.diagnosis.ready"
SUBSCRIBED_TOPICS = [
    TOPIC_HITL_ACTION_REQUESTED,
    TOPIC_OPS_RUN_COMPLETED,
    TOPIC_SCHEDULER_JOB_EXECUTED,
    TOPIC_CI_DIAGNOSIS_READY,
    TOPIC_IL_DEALS_PRICE_DROP,
    TOPIC_IL_DEALS_HOT_DIGEST,
    *PHASE45_OREF_TOPICS,
]

settings = get_notification_settings()
dispatcher = NotificationDispatcher(settings=settings)
event_bus = KafkaEventBus(
    service_name=settings.service_name,
    bootstrap_servers=settings.kafka_bootstrap_servers,
    enabled=settings.kafka_enabled,
)
_notified_hitl_action_ids: set[str] = set()


def resolve_hook(name: str, default: Any) -> Any:
    """Resolve a potentially monkeypatched symbol from notification_service.main."""
    main_mod = sys.modules.get("services.notification_service.main")
    return getattr(main_mod, name, default) if main_mod is not None else default


async def handle_kafka_event(topic: str, event: DomainEvent) -> None:
    """Format Kafka domain events into mobile alerts and dispatch via Telegram/Slack."""
    payload = event.payload

    if topic == TOPIC_HITL_ACTION_REQUESTED or event.event_type == TOPIC_HITL_ACTION_REQUESTED:
        action_id = str(payload.get("action_id") or event.event_id[:8])
        if action_id in _notified_hitl_action_ids:
            return
        _notified_hitl_action_ids.add(action_id)
        inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
        dry_run_preview = payload.get("dry_run_preview") or inner.get("dry_run_preview")
        text = format_hitl_card(
            action_id,
            str(payload.get("agent_name") or "UnknownAgent"),
            str(payload.get("action_type") or "action"),
            str(payload.get("summary") or "Pending approval required"),
            dry_run_preview=dry_run_preview,
        )
        await dispatcher.dispatch(
            text=text, event_type=event.event_type, action_id=action_id,
            title="HITL Approval Requested", dry_run_preview=dry_run_preview,
        )
        return

    if topic == TOPIC_OPS_RUN_COMPLETED or event.event_type == TOPIC_OPS_RUN_COMPLETED:
        if payload.get("source") == "telegram":
            return
        if payload.get("source") == "voice_webrtc":
            task_id = str(payload.get("task_id") or "N/A")
            title = str(payload.get("title") or payload.get("summary") or "משימה ללא כותרת")
            priority = str(payload.get("priority") or "medium")
            project = str(payload.get("project") or "כללי")
            text = (
                "🎙️ **משימה חדשה נוצרה משיחה קולית**\n"
                "───────────────\n"
                f"🆔 **מזהה:** `{task_id}`\n"
                f"📌 **כותרת:** {title}\n"
                f"⚡ **עדיפות:** `{priority}`\n"
                f"📁 **פרויקט:** `{project}`"
            )
            await dispatcher.dispatch(
                text=text, event_type=event.event_type, title="Voice Task Created", channels=["telegram"]
            )
            return
        summary = str(payload.get("summary") or "Ops run finished")
        text = (
            "🤖 **הרצת צוות הסוכנים הושלמה**\n"
            "───────────────\n"
            f"🛡️ **ממתינות לאישור:** `{payload.get('pending_actions_count', 0)}`\n\n"
            f"> {summary[:280]}"
        )
        await dispatcher.dispatch(text=text, event_type=event.event_type, title="Ops Crew Run Completed")
        return

    if topic == TOPIC_SCHEDULER_JOB_EXECUTED or event.event_type == TOPIC_SCHEDULER_JOB_EXECUTED:
        job_id = str(payload.get("job_id") or "unknown")
        result_obj = payload.get("result")
        out_snippet = str(result_obj.get("supervisor_output") or "") if isinstance(result_obj, dict) else ""
        text = format_scheduler_card(
            str(payload.get("name") or job_id), job_id,
            str(payload.get("job_type") or "job"), str(payload.get("status") or "unknown"), out_snippet,
        )
        await dispatcher.dispatch(text=text, event_type=event.event_type, title="Scheduled Job Executed")
        return

    if topic == TOPIC_CI_DIAGNOSIS_READY or event.event_type == TOPIC_CI_DIAGNOSIS_READY:
        action_id = str(payload.get("action_id") or f"ci_{event.event_id[:8]}")
        root_cause = str(payload.get("root_cause") or "Root cause analysis unavailable")
        patch = str(payload.get("patch_suggestion") or payload.get("fix_proposal") or "No patch suggested")
        text = (
            f"*CI Self-Healing Diagnosis Ready*\n"
            f"• Action ID: `{action_id}`\n"
            f"• Repo: `{payload.get('repository') or 'unknown/repo'}` | Workflow: `{payload.get('workflow_name') or 'CI'}` (run `{payload.get('run_id') or 'n/a'}`)\n"
            f"• Root Cause: {root_cause[:400]}\n"
            f"• Patch Suggestion:\n```\n{patch[:800]}\n```"
        )
        debounce_key = str(payload.get("debounce_key") or "").strip() or None
        await dispatcher.dispatch(
            text=text, event_type=TOPIC_CI_DIAGNOSIS_READY, action_id=action_id,
            title="CI Self-Healing Diagnosis Ready", channels=["telegram"],
            include_edit=True, debounce_key=debounce_key,
        )
        return

    if topic == TOPIC_IL_DEALS_PRICE_DROP or event.event_type == TOPIC_IL_DEALS_PRICE_DROP:
        from services.notification_service.services.deals_commands import format_price_drop_alert_he

        text = format_price_drop_alert_he(payload)
        await dispatcher.dispatch(
            text=text, event_type=TOPIC_IL_DEALS_PRICE_DROP,
            title="Israel Deal Price Drop", channels=["telegram"],
        )
        return

    if topic == TOPIC_IL_DEALS_HOT_DIGEST or event.event_type == TOPIC_IL_DEALS_HOT_DIGEST:
        from services.notification_service.services.deals_v2_ui import format_hot_deals_he

        await dispatcher.dispatch(
            text=format_hot_deals_he(payload), event_type=TOPIC_IL_DEALS_HOT_DIGEST,
            title="Israel Hot Deals Digest", channels=["telegram"],
        )
        return

    if topic in PHASE45_OREF_TOPICS or event.event_type in PHASE45_OREF_TOPICS:
        from services.notification_service.services.oref_event_handler import handle_oref_event

        resolved_topic = event.event_type if event.event_type in PHASE45_OREF_TOPICS else topic
        await handle_oref_event(resolved_topic, event, dispatcher=dispatcher, settings_obj=settings)
        return

    logger.debug("Ignoring unhandled topic=%s event_type=%s", topic, event.event_type)

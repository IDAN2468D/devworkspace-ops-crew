from collections.abc import Callable
from typing import Any

import httpx

from services.hitl_service.config import get_hitl_settings
from services.hitl_service.policy_engine import RiskLevel
from services.hitl_service.rollback_handlers_ext import register_phase10_rollback_handlers
from shared.google_auth import load_google_access_token, refresh_google_access_token
from shared.observability import InMemoryMetricsRegistry

METRIC_HITL_ACTIONS_UNDONE = "hitl_actions_undone_total"
_METRIC_HELP_UNDONE = "Total number of HITL actions undone via compensating rollback."

settings = get_hitl_settings()


class UndoNotSupportedError(ValueError):
    """Raised when an action_type does not have a compensating undo handler."""


class RollbackNotReadyError(ValueError):
    """Raised when a high/critical action fails pre-execution rollback readiness verification."""


def _delete_with_google_refresh(url: str, access_token: str) -> httpx.Response:
    resp = httpx.delete(url, headers={"Authorization": f"Bearer {access_token}"}, timeout=15.0)
    if resp.status_code == 401:
        refreshed = refresh_google_access_token(settings.google_user_token_path)
        if refreshed:
            resp = httpx.delete(url, headers={"Authorization": f"Bearer {refreshed}"}, timeout=15.0)
    resp.raise_for_status()
    return resp


def _undo_gmail_draft(payload: dict[str, Any], execution_result: dict[str, Any] | None) -> dict[str, Any]:
    result = execution_result or {}
    draft_id = result.get("draft_id")
    access_token = load_google_access_token(settings.google_user_token_path) if settings.use_real_mcp else None

    if settings.use_real_mcp and access_token and draft_id and result.get("mode") == "live":
        _delete_with_google_refresh(
            f"https://gmail.googleapis.com/gmail/v1/users/me/drafts/{draft_id}",
            access_token,
        )
        return {
            "mode": "live",
            "undone": True,
            "compensating_action": "delete_draft",
            "draft_id": draft_id,
        }

    return {
        "mode": "dry_run",
        "undone": True,
        "compensating_action": "delete_draft",
        "draft_id": draft_id or "dry_run_draft",
        "to": payload.get("to"),
        "subject": payload.get("subject"),
    }


def _undo_calendar_event(payload: dict[str, Any], execution_result: dict[str, Any] | None) -> dict[str, Any]:
    result = execution_result or {}
    event_id = result.get("event_id")
    access_token = load_google_access_token(settings.google_user_token_path) if settings.use_real_mcp else None

    if settings.use_real_mcp and access_token and event_id and result.get("mode") == "live":
        _delete_with_google_refresh(
            f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{event_id}",
            access_token,
        )
        return {
            "mode": "live",
            "undone": True,
            "compensating_action": "cancel_event",
            "event_id": event_id,
        }

    return {
        "mode": "dry_run",
        "undone": True,
        "compensating_action": "cancel_event",
        "event_id": event_id or "dry_run_event",
        "summary": payload.get("summary"),
    }


ROLLBACK_HANDLERS: dict[str, Callable[[dict[str, Any], dict[str, Any] | None], dict[str, Any]]] = {
    "gmail_draft": _undo_gmail_draft,
    "calendar_event_create": _undo_calendar_event,
}
register_phase10_rollback_handlers(ROLLBACK_HANDLERS)


def verify_rollback_ready(
    action_type: str,
    risk_level: str | RiskLevel,
    payload: dict[str, Any],
    *,
    require_reversible: bool = False,
) -> dict[str, Any]:
    """Verify rollback readiness before executing high/critical actions."""
    normalized_risk = str(risk_level).strip().upper()
    has_handler = action_type in ROLLBACK_HANDLERS
    has_plan = bool(payload.get("rollback_plan"))
    acknowledged = bool(payload.get("rollback_acknowledged"))

    if require_reversible and not has_handler:
        raise RollbackNotReadyError(
            f"Action '{action_type}' ({normalized_risk}) requires an automated rollback handler"
        )

    if normalized_risk == RiskLevel.CRITICAL.value and not (has_handler or has_plan or acknowledged):
        raise RollbackNotReadyError(
            f"CRITICAL action '{action_type}' requires a registered rollback handler or explicit 'rollback_plan' before execution"
        )

    if normalized_risk == RiskLevel.HIGH.value and not payload:
        raise RollbackNotReadyError(
            f"HIGH-risk action '{action_type}' cannot verify rollback readiness with an empty payload"
        )

    strategy = (
        "compensating_handler"
        if has_handler
        else ("explicit_rollback_plan" if has_plan else "non_reversible_acknowledged")
    )
    return {
        "ready": True,
        "risk_level": normalized_risk,
        "reversible": has_handler,
        "strategy": strategy,
        "has_rollback_plan": has_plan,
    }


def execute_rollback(
    action_type: str,
    payload: dict[str, Any],
    execution_result: dict[str, Any] | None,
    *,
    tenant_id: str = "default",
    metrics_registry: InMemoryMetricsRegistry | None = None,
) -> dict[str, Any]:
    handler = ROLLBACK_HANDLERS.get(action_type)
    if handler is None:
        raise UndoNotSupportedError(f"Compensating undo is not supported for action_type '{action_type}'")

    rollback_result = handler(payload, execution_result)
    if metrics_registry is not None:
        metrics_registry.inc_counter(
            METRIC_HITL_ACTIONS_UNDONE,
            _METRIC_HELP_UNDONE,
            {
                "action_type": action_type,
                "tenant_id": tenant_id,
                "mode": str(rollback_result.get("mode", "dry_run")),
            },
        )
    return rollback_result

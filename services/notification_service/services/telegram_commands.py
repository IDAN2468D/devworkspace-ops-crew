"""Backwards-compatible facade for Telegram slash-command and task handlers."""

from services.notification_service.services.commands_briefing import (
    _handle_delete_job_command,
    _handle_jobs_command,
    _handle_schedule_command,
    _handle_trigger_command,
    _run_telegram_ops_task,
)
from services.notification_service.services.commands_hitl import (
    _handle_clear_session_command,
    _handle_edit_command,
    _handle_pending_command,
    _send_safe,
)

__all__ = [
    "_handle_clear_session_command",
    "_handle_delete_job_command",
    "_handle_edit_command",
    "_handle_jobs_command",
    "_handle_pending_command",
    "_handle_schedule_command",
    "_handle_trigger_command",
    "_run_telegram_ops_task",
    "_send_safe",
]

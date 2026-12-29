from collections.abc import Callable
from typing import Any

import httpx

from services.hitl_service import handlers_phase39 as _p39
from services.hitl_service.config import get_hitl_settings
from services.hitl_service.executors.drive_pdf import (
    execute_drive_upload_pdf as _execute_drive_upload_pdf,
)
from services.hitl_service.executors.github import (
    execute_github_issue as _execute_github_issue,
)
from services.hitl_service.executors.github import (
    execute_github_pr_review as _execute_github_pr_review,
)
from services.hitl_service.executors.google_workspace import (
    execute_calendar_event as _execute_calendar_event,
)
from services.hitl_service.executors.google_workspace import (
    execute_drive_move as _execute_drive_move,
)
from services.hitl_service.executors.google_workspace import (
    execute_gmail_draft as _execute_gmail_draft,
)
from services.hitl_service.executors.google_workspace import (
    execute_gmail_send as _execute_gmail_send,
)
from services.hitl_service.executors.google_workspace import (
    load_google_token as _load_google_access_token,
)
from services.hitl_service.executors.preview import (
    build_dry_run_preview as _base_build_dry_run_preview,
)
from services.hitl_service.handlers_phase7 import PHASE7_HANDLERS
from services.hitl_service.handlers_phase7 import (
    execute_docs_drift_pr as _execute_docs_drift_pr,
)
from services.hitl_service.handlers_phase7 import (
    execute_finops_router_policy_update as _execute_finops_router_policy_update,
)
from services.hitl_service.handlers_phase7 import (
    execute_release_publish_tag as _execute_release_publish_tag,
)
from services.hitl_service.handlers_phase7 import (
    execute_save_learning as _execute_save_learning,
)
from services.hitl_service.handlers_phase7 import (
    execute_security_cve_patch_pr as _execute_security_cve_patch_pr,
)
from services.hitl_service.handlers_phase7 import (
    execute_sre_deployment_rollback as _execute_sre_deployment_rollback,
)
from services.hitl_service.handlers_phase8 import PHASE8_HANDLERS, build_phase8_dry_run_preview
from services.hitl_service.handlers_phase9 import PHASE9_HANDLERS, build_phase9_dry_run_preview
from services.hitl_service.handlers_phase18 import PHASE18_HANDLERS, build_phase18_dry_run_preview
from services.hitl_service.handlers_phase19 import PHASE19_HANDLERS, build_phase19_dry_run_preview
from services.hitl_service.handlers_phase21 import PHASE21_HANDLERS, build_phase21_dry_run_preview
from services.hitl_service.handlers_phase22 import PHASE22_HANDLERS, build_phase22_dry_run_preview
from services.hitl_service.handlers_phase31 import (
    PHASE31_HANDLERS,
    build_phase31_dry_run_preview,
    execute_saas_secret_rotate,
)
from services.hitl_service.handlers_phase34 import (
    PHASE34_HANDLERS,
    build_phase34_dry_run_preview,
    execute_career_outreach_draft,
    execute_contract_counter_draft,
)
from services.hitl_service.handlers_phase35 import (
    PHASE35_HANDLERS,
    build_phase35_dry_run_preview,
    execute_car_insurance_quote_draft,
    execute_meeting_followup_bundle,
    execute_saas_plan_override,
    execute_subscription_cancel_draft,
)
from services.hitl_service.handlers_phase36 import (
    PHASE36_HANDLERS,
    build_phase36_dry_run_preview,
    execute_pc_autopilot_execute_plan,
)
from services.hitl_service.handlers_phase38 import (
    PHASE38_HANDLERS,
    build_phase38_dry_run_preview,
    execute_browser_use_submit_action,
)

settings = get_hitl_settings()
PHASE39_HANDLERS, build_phase39_dry_run_preview = _p39.PHASE39_HANDLERS, _p39.build_phase39_dry_run_preview
execute_k8s_rollout_restart, execute_k8s_scale_deployment = _p39.execute_k8s_rollout_restart, _p39.execute_k8s_scale_deployment


def build_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build a dry-run preview, routing Phase 8/9/18/19/21 actions to their dedicated preview builders."""
    if action_type in PHASE8_HANDLERS:
        return build_phase8_dry_run_preview(action_type, payload)
    if action_type in PHASE9_HANDLERS:
        return build_phase9_dry_run_preview(action_type, payload)
    if action_type in PHASE18_HANDLERS:
        return build_phase18_dry_run_preview(action_type, payload)
    if action_type in PHASE19_HANDLERS:
        return build_phase19_dry_run_preview(action_type, payload)
    if action_type in PHASE21_HANDLERS:
        return build_phase21_dry_run_preview(action_type, payload)
    if action_type in PHASE22_HANDLERS:
        return build_phase22_dry_run_preview(action_type, payload)
    if action_type in PHASE31_HANDLERS:
        return build_phase31_dry_run_preview(action_type, payload)
    if action_type in PHASE34_HANDLERS:
        return build_phase34_dry_run_preview(action_type, payload)
    if action_type in PHASE35_HANDLERS:
        return build_phase35_dry_run_preview(action_type, payload)
    if action_type in PHASE36_HANDLERS:
        return build_phase36_dry_run_preview(action_type, payload)
    if action_type in PHASE38_HANDLERS:
        return build_phase38_dry_run_preview(action_type, payload)
    if action_type in PHASE39_HANDLERS:
        return build_phase39_dry_run_preview(action_type, payload)
    return _base_build_dry_run_preview(action_type, payload)


WRITE_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "gmail_draft": _execute_gmail_draft,
    "gmail_send": _execute_gmail_send,
    "drive_move": _execute_drive_move,
    "drive_upload_pdf": _execute_drive_upload_pdf,
    "calendar_event_create": _execute_calendar_event,
    "github_issue": _execute_github_issue,
    "github_pr_review": _execute_github_pr_review,
    **PHASE7_HANDLERS,
    **PHASE8_HANDLERS,
    **PHASE9_HANDLERS,
    **PHASE18_HANDLERS,
    **PHASE19_HANDLERS,
    **PHASE21_HANDLERS,
    **PHASE22_HANDLERS,
    "saas_secret_rotate": execute_saas_secret_rotate,
    **PHASE34_HANDLERS,
    **PHASE35_HANDLERS,
    **PHASE36_HANDLERS,
    **PHASE38_HANDLERS,
    **PHASE39_HANDLERS,
}
ACTION_HANDLERS = WRITE_HANDLERS

__all__ = [
    "ACTION_HANDLERS",
    "PHASE7_HANDLERS",
    "PHASE8_HANDLERS",
    "PHASE9_HANDLERS",
    "PHASE18_HANDLERS",
    "PHASE19_HANDLERS",
    "PHASE21_HANDLERS",
    "PHASE22_HANDLERS",
    "PHASE31_HANDLERS",
    "PHASE34_HANDLERS",
    "PHASE35_HANDLERS",
    "PHASE36_HANDLERS",
    "PHASE38_HANDLERS", "PHASE39_HANDLERS",
    "WRITE_HANDLERS",
    "_execute_calendar_event",
    "_execute_docs_drift_pr",
    "_execute_drive_move",
    "_execute_drive_upload_pdf",
    "_execute_finops_router_policy_update",
    "_execute_github_issue",
    "_execute_github_pr_review",
    "_execute_gmail_draft",
    "_execute_gmail_send",
    "_execute_release_publish_tag",
    "_execute_save_learning",
    "_execute_security_cve_patch_pr",
    "_execute_sre_deployment_rollback",
    "_load_google_access_token",
    "build_dry_run_preview",
    "build_phase8_dry_run_preview",
    "build_phase9_dry_run_preview",
    "build_phase18_dry_run_preview",
    "build_phase19_dry_run_preview",
    "build_phase21_dry_run_preview",
    "build_phase22_dry_run_preview",
    "build_phase31_dry_run_preview",
    "build_phase34_dry_run_preview",
    "build_phase35_dry_run_preview",
    "build_phase36_dry_run_preview",
    "build_phase38_dry_run_preview", "build_phase39_dry_run_preview",
    "execute_browser_use_submit_action", "execute_k8s_rollout_restart", "execute_k8s_scale_deployment",
    "execute_car_insurance_quote_draft",
    "execute_career_outreach_draft",
    "execute_contract_counter_draft",
    "execute_meeting_followup_bundle",
    "execute_pc_autopilot_execute_plan",
    "execute_saas_plan_override",
    "execute_saas_secret_rotate",
    "execute_subscription_cancel_draft",
    "httpx",
    "settings",
]

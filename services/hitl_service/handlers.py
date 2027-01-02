from collections.abc import Callable
from typing import Any

import httpx

from services.hitl_service import handlers_phase31 as _p31
from services.hitl_service import handlers_phase34 as _p34
from services.hitl_service import handlers_phase35 as _p35
from services.hitl_service import handlers_phase36 as _p36
from services.hitl_service import handlers_phase38 as _p38
from services.hitl_service import handlers_phase39 as _p39
from services.hitl_service import handlers_phase40 as _p40
from services.hitl_service import handlers_phase41 as _p41
from services.hitl_service import handlers_phase42 as _p42
from services.hitl_service import handlers_phase43 as _p43
from services.hitl_service import handlers_phase45_oref as _p45
from services.hitl_service import handlers_phase46 as _p46
from services.hitl_service import handlers_phase47_oref as _p47
from services.hitl_service import handlers_phase48a_oref as _p48a
from services.hitl_service import handlers_phase48b_oref as _p48b
from services.hitl_service import handlers_phase49_oref as _p49
from services.hitl_service.config import get_hitl_settings
from services.hitl_service.executors.drive_pdf import (
    execute_drive_upload_pdf as _execute_drive_upload_pdf,
)
from services.hitl_service.executors.github import execute_github_issue as _execute_github_issue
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
from services.hitl_service.handlers_phase7 import execute_docs_drift_pr as _execute_docs_drift_pr
from services.hitl_service.handlers_phase7 import (
    execute_finops_router_policy_update as _execute_finops_router_policy_update,
)
from services.hitl_service.handlers_phase7 import (
    execute_release_publish_tag as _execute_release_publish_tag,
)
from services.hitl_service.handlers_phase7 import execute_save_learning as _execute_save_learning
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
from shared.il_bills_guard import is_forbidden_payment

settings = get_hitl_settings()
PHASE31_HANDLERS, build_phase31_dry_run_preview, execute_saas_secret_rotate = _p31.PHASE31_HANDLERS, _p31.build_phase31_dry_run_preview, _p31.execute_saas_secret_rotate
PHASE34_HANDLERS, build_phase34_dry_run_preview = _p34.PHASE34_HANDLERS, _p34.build_phase34_dry_run_preview
execute_career_outreach_draft, execute_contract_counter_draft = _p34.execute_career_outreach_draft, _p34.execute_contract_counter_draft
PHASE35_HANDLERS, build_phase35_dry_run_preview = _p35.PHASE35_HANDLERS, _p35.build_phase35_dry_run_preview
execute_car_insurance_quote_draft, execute_meeting_followup_bundle = _p35.execute_car_insurance_quote_draft, _p35.execute_meeting_followup_bundle
execute_saas_plan_override, execute_subscription_cancel_draft = _p35.execute_saas_plan_override, _p35.execute_subscription_cancel_draft
PHASE36_HANDLERS, build_phase36_dry_run_preview, execute_pc_autopilot_execute_plan = _p36.PHASE36_HANDLERS, _p36.build_phase36_dry_run_preview, _p36.execute_pc_autopilot_execute_plan
PHASE38_HANDLERS, build_phase38_dry_run_preview, execute_browser_use_submit_action = _p38.PHASE38_HANDLERS, _p38.build_phase38_dry_run_preview, _p38.execute_browser_use_submit_action
PHASE39_HANDLERS, build_phase39_dry_run_preview = _p39.PHASE39_HANDLERS, _p39.build_phase39_dry_run_preview
execute_k8s_rollout_restart, execute_k8s_scale_deployment = _p39.execute_k8s_rollout_restart, _p39.execute_k8s_scale_deployment
PHASE40_HANDLERS, build_phase40_dry_run_preview = _p40.PHASE40_HANDLERS, _p40.build_phase40_dry_run_preview
execute_crm_create_lead, execute_crm_stage_transition = _p40.execute_crm_create_lead, _p40.execute_crm_stage_transition
PHASE41_HANDLERS, build_phase41_dry_run_preview = _p41.PHASE41_HANDLERS, _p41.build_phase41_dry_run_preview
execute_mcp_broker_invoke_write, execute_mcp_broker_register_server, execute_mcp_broker_remove_server = _p41.execute_mcp_broker_invoke_write, _p41.execute_mcp_broker_register_server, _p41.execute_mcp_broker_remove_server
PHASE42_HANDLERS, build_phase42_dry_run_preview, execute_il_bills_save_record, execute_il_bills_send_appeal = _p42.PHASE42_HANDLERS, _p42.build_phase42_dry_run_preview, _p42.execute_il_bills_save_record, _p42.execute_il_bills_send_appeal
PHASE43_HANDLERS, build_phase43_dry_run_preview, execute_brain_ingest_source, execute_brain_merge_nodes, execute_brain_prune_subgraph = _p43.PHASE43_HANDLERS, _p43.build_phase43_dry_run_preview, _p43.execute_brain_ingest_source, _p43.execute_brain_merge_nodes, _p43.execute_brain_prune_subgraph
PHASE45_OREF_HANDLERS, build_phase45_oref_dry_run_preview, execute_oref_subscribe_city, execute_oref_unsubscribe_city = _p45.PHASE45_OREF_HANDLERS, _p45.build_phase45_oref_dry_run_preview, _p45.execute_oref_subscribe_city, _p45.execute_oref_unsubscribe_city
PHASE46_HANDLERS, build_phase46_dry_run_preview, execute_slo_create_action_item, execute_slo_freeze_deployments, execute_slo_resolve_incident = _p46.PHASE46_HANDLERS, _p46.build_phase46_dry_run_preview, _p46.execute_slo_create_action_item, _p46.execute_slo_freeze_deployments, _p46.execute_slo_resolve_incident
PHASE47_OREF_HANDLERS, build_phase47_oref_dry_run_preview, execute_oref_notify_meeting_pause = _p47.PHASE47_OREF_HANDLERS, _p47.build_phase47_oref_dry_run_preview, _p47.execute_oref_notify_meeting_pause
PHASE48A_OREF_HANDLERS, build_phase48a_oref_dry_run_preview = _p48a.PHASE48A_OREF_HANDLERS, _p48a.build_phase48a_oref_dry_run_preview
execute_oref_kit_mutate, execute_oref_policy_meeting_shift, execute_oref_shelter_report = _p48a.execute_oref_kit_mutate, _p48a.execute_oref_policy_meeting_shift, _p48a.execute_oref_shelter_report
PHASE48B_OREF_HANDLERS, build_phase48b_oref_dry_run_preview = _p48b.PHASE48B_OREF_HANDLERS, _p48b.build_phase48b_oref_dry_run_preview
execute_oref_family_broadcast, execute_oref_family_escalate = _p48b.execute_oref_family_broadcast, _p48b.execute_oref_family_escalate
execute_oref_continuity_tag_slo, execute_oref_continuity_autoresponder, execute_oref_continuity_freeze_k8s = _p48b.execute_oref_continuity_tag_slo, _p48b.execute_oref_continuity_autoresponder, _p48b.execute_oref_continuity_freeze_k8s
PHASE49_OREF_HANDLERS, build_phase49_oref_dry_run_preview, execute_oref_live_drill = _p49.PHASE49_OREF_HANDLERS, _p49.build_phase49_oref_dry_run_preview, _p49.execute_oref_live_drill


def build_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build a dry-run preview, routing Phase 8–45 actions to their dedicated preview builders."""
    for h_map, builder in (
        (PHASE8_HANDLERS, build_phase8_dry_run_preview), (PHASE9_HANDLERS, build_phase9_dry_run_preview),
        (PHASE18_HANDLERS, build_phase18_dry_run_preview), (PHASE19_HANDLERS, build_phase19_dry_run_preview),
        (PHASE21_HANDLERS, build_phase21_dry_run_preview), (PHASE22_HANDLERS, build_phase22_dry_run_preview),
        (PHASE31_HANDLERS, build_phase31_dry_run_preview), (PHASE34_HANDLERS, build_phase34_dry_run_preview),
        (PHASE35_HANDLERS, build_phase35_dry_run_preview), (PHASE36_HANDLERS, build_phase36_dry_run_preview),
        (PHASE38_HANDLERS, build_phase38_dry_run_preview), (PHASE39_HANDLERS, build_phase39_dry_run_preview),
        (PHASE40_HANDLERS, build_phase40_dry_run_preview), (PHASE41_HANDLERS, build_phase41_dry_run_preview),
        (PHASE42_HANDLERS, build_phase42_dry_run_preview), (PHASE43_HANDLERS, build_phase43_dry_run_preview),
        (PHASE45_OREF_HANDLERS, build_phase45_oref_dry_run_preview),
        (PHASE46_HANDLERS, build_phase46_dry_run_preview),
        (PHASE47_OREF_HANDLERS, build_phase47_oref_dry_run_preview),
        (PHASE48A_OREF_HANDLERS, build_phase48a_oref_dry_run_preview),
        (PHASE48B_OREF_HANDLERS, build_phase48b_oref_dry_run_preview),
        (PHASE49_OREF_HANDLERS, build_phase49_oref_dry_run_preview),
    ):
        if action_type in h_map:
            return builder(action_type, payload)
    if is_forbidden_payment(action_type, payload):
        return build_phase42_dry_run_preview(action_type, payload)
    return _base_build_dry_run_preview(action_type, payload)


WRITE_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "gmail_draft": _execute_gmail_draft,
    "gmail_send": _execute_gmail_send,
    "drive_move": _execute_drive_move,
    "drive_upload_pdf": _execute_drive_upload_pdf,
    "calendar_event_create": _execute_calendar_event,
    "github_issue": _execute_github_issue,
    "github_pr_review": _execute_github_pr_review,
    **PHASE7_HANDLERS, **PHASE8_HANDLERS, **PHASE9_HANDLERS, **PHASE18_HANDLERS, **PHASE19_HANDLERS,
    **PHASE21_HANDLERS, **PHASE22_HANDLERS, "saas_secret_rotate": execute_saas_secret_rotate,
    **PHASE34_HANDLERS, **PHASE35_HANDLERS, **PHASE36_HANDLERS, **PHASE38_HANDLERS, **PHASE39_HANDLERS,
    **PHASE40_HANDLERS, **PHASE41_HANDLERS, **PHASE42_HANDLERS, **PHASE43_HANDLERS, **PHASE45_OREF_HANDLERS, **PHASE46_HANDLERS, **PHASE47_OREF_HANDLERS, **PHASE48A_OREF_HANDLERS, **PHASE48B_OREF_HANDLERS, **PHASE49_OREF_HANDLERS,
}
ACTION_HANDLERS = WRITE_HANDLERS

__all__ = [
    "ACTION_HANDLERS", "WRITE_HANDLERS", "PHASE7_HANDLERS", "PHASE8_HANDLERS", "PHASE9_HANDLERS",
    "PHASE18_HANDLERS", "PHASE19_HANDLERS", "PHASE21_HANDLERS", "PHASE22_HANDLERS", "PHASE31_HANDLERS",
    "PHASE34_HANDLERS", "PHASE35_HANDLERS", "PHASE36_HANDLERS", "PHASE38_HANDLERS", "PHASE39_HANDLERS",
    "PHASE40_HANDLERS", "PHASE41_HANDLERS", "PHASE42_HANDLERS", "PHASE43_HANDLERS", "PHASE45_OREF_HANDLERS", "PHASE46_HANDLERS", "PHASE47_OREF_HANDLERS", "PHASE48A_OREF_HANDLERS", "PHASE48B_OREF_HANDLERS", "PHASE49_OREF_HANDLERS",
    "_execute_calendar_event", "_execute_docs_drift_pr", "_execute_drive_move", "_execute_drive_upload_pdf",
    "_execute_finops_router_policy_update", "_execute_github_issue", "_execute_github_pr_review",
    "_execute_gmail_draft", "_execute_gmail_send", "_execute_release_publish_tag", "_execute_save_learning",
    "_execute_security_cve_patch_pr", "_execute_sre_deployment_rollback", "_load_google_access_token",
    "build_dry_run_preview", "build_phase8_dry_run_preview", "build_phase9_dry_run_preview",
    "build_phase18_dry_run_preview", "build_phase19_dry_run_preview", "build_phase21_dry_run_preview",
    "build_phase22_dry_run_preview", "build_phase31_dry_run_preview", "build_phase34_dry_run_preview",
    "build_phase35_dry_run_preview", "build_phase36_dry_run_preview", "build_phase38_dry_run_preview",
    "build_phase39_dry_run_preview", "build_phase40_dry_run_preview", "build_phase41_dry_run_preview",
    "build_phase42_dry_run_preview", "build_phase43_dry_run_preview", "build_phase45_oref_dry_run_preview", "build_phase46_dry_run_preview", "build_phase47_oref_dry_run_preview", "build_phase48a_oref_dry_run_preview", "build_phase48b_oref_dry_run_preview", "build_phase49_oref_dry_run_preview",
    "execute_brain_ingest_source", "execute_brain_merge_nodes", "execute_brain_prune_subgraph",
    "execute_browser_use_submit_action", "execute_crm_create_lead", "execute_crm_stage_transition",
    "execute_il_bills_save_record", "execute_il_bills_send_appeal", "execute_k8s_rollout_restart",
    "execute_k8s_scale_deployment", "execute_mcp_broker_invoke_write", "execute_mcp_broker_register_server",
    "execute_mcp_broker_remove_server", "execute_car_insurance_quote_draft", "execute_career_outreach_draft",
    "execute_contract_counter_draft", "execute_meeting_followup_bundle", "execute_oref_subscribe_city",
    "execute_oref_continuity_autoresponder", "execute_oref_continuity_freeze_k8s", "execute_oref_continuity_tag_slo",
    "execute_oref_family_broadcast", "execute_oref_family_escalate", "execute_oref_kit_mutate", "execute_oref_live_drill",
    "execute_oref_notify_meeting_pause", "execute_oref_policy_meeting_shift",
    "execute_oref_shelter_report", "execute_oref_unsubscribe_city", "execute_pc_autopilot_execute_plan", "execute_saas_plan_override",
    "execute_saas_secret_rotate", "execute_slo_create_action_item", "execute_slo_freeze_deployments", "execute_slo_resolve_incident", "execute_subscription_cancel_draft", "httpx", "settings",
]

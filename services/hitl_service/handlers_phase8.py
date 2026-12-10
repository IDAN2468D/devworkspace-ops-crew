"""Phase 8 HITL v2 dry-run previews and safe offline/in-memory action executors (16 actions)."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx

EXECUTED_PHASE8_ACTIONS: list[dict[str, Any]] = []


def _record_exec(
    action_type: str,
    target: str,
    details: dict[str, Any],
    *,
    reversible: bool = True,
    compensating_action: str | None = None,
    rollback_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ref_id = f"p8_{uuid4().hex[:10]}"
    entry = {
        "mode": "dry_run",
        "action_type": action_type,
        "execution_ref": ref_id,
        "target": target,
        "executed_at": datetime.now(UTC).isoformat(),
        **details,
        "rollback_payload": {
            "reversible": reversible,
            "compensating_action": compensating_action,
            "execution_ref": ref_id,
            **(rollback_meta or {}),
        },
    }
    EXECUTED_PHASE8_ACTIONS.append(entry)
    return entry


def execute_notion_page_create(payload: dict[str, Any]) -> dict[str, Any]:
    title, parent = str(payload.get("title") or "Untitled Notion Page"), str(payload.get("parent_id") or "root")
    return _record_exec("notion_page_create", parent, {"created": True, "title": title, "parent_id": parent}, compensating_action="archive_notion_page")


def execute_obsidian_note_create(payload: dict[str, Any]) -> dict[str, Any]:
    path = str(payload.get("path") or "Inbox/note.md")
    return _record_exec("obsidian_note_create", path, {"created": True, "path": path, "chars": len(str(payload.get("content") or ""))}, compensating_action="delete_obsidian_note", rollback_meta={"path": path})


def execute_todoist_task_create(payload: dict[str, Any]) -> dict[str, Any]:
    content, project = str(payload.get("content") or "New task"), str(payload.get("project_id") or "inbox")
    return _record_exec("todoist_task_create", project, {"created": True, "content": content, "due_string": payload.get("due_string")}, compensating_action="delete_todoist_task")


def execute_airtable_record_create(payload: dict[str, Any]) -> dict[str, Any]:
    table = str(payload.get("table") or "Records")
    return _record_exec("airtable_record_create", table, {"created": True, "table": table, "fields": dict(payload.get("fields") or {})}, compensating_action="delete_airtable_record", rollback_meta={"table": table})


def _call_live_canva_mcp(operation: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    if os.getenv("USE_REAL_MCP", "false").lower() != "true":
        return None
    ops_url = os.getenv("OPS_AGENT_SERVICE_URL", "http://ops-agent-service:8004").rstrip("/")
    try:
        resp = httpx.post(f"{ops_url}/api/v1/ops/canva/execute", json={"operation": operation, "payload": payload}, timeout=115.0)
        if resp.status_code == 200:
            return dict(resp.json())
    except Exception:
        return None
    return None


def execute_canva_export_design(payload: dict[str, Any]) -> dict[str, Any]:
    design_id, fmt = str(payload.get("design_id") or "design_mock"), str(payload.get("format") or "pdf").lower()
    live = _call_live_canva_mcp("export", {"design_id": design_id, "format": fmt})
    details: dict[str, Any] = {"exported": True, "design_id": design_id, "format": fmt}
    if live:
        details["live"] = live
    return _record_exec("canva_export_design", design_id, details, reversible=False, rollback_meta={"reason": "Export artifact is read-only"})


def execute_canva_create_design(payload: dict[str, Any]) -> dict[str, Any]:
    brief = str(payload.get("brief") or "New Canva design")
    live = _call_live_canva_mcp("create", dict(payload))
    details: dict[str, Any] = {"created": True, "brief": brief[:200], "format": payload.get("format")}
    if live:
        details["live"] = live
    return _record_exec("canva_create_design", brief[:60], details, reversible=False, rollback_meta={"reason": "Created Canva design can be deleted in Canva"})


def execute_spotify_playback_control(payload: dict[str, Any]) -> dict[str, Any]:
    cmd, playlist = str(payload.get("command") or "play"), str(payload.get("playlist_uri") or "spotify:playlist:deep_work")
    return _record_exec("spotify_playback_control", playlist, {"controlled": True, "command": cmd, "playlist_uri": playlist}, compensating_action="spotify_pause")


def execute_ha_scene_safe(payload: dict[str, Any]) -> dict[str, Any]:
    entity, act = str(payload.get("entity_id") or "scene.focus_lights"), str(payload.get("action") or "turn_on")
    return _record_exec("ha_scene_safe", entity, {"applied": True, "entity_id": entity, "action": act, "is_sensitive": False}, compensating_action="ha_restore_previous_scene", rollback_meta={"entity_id": entity})


def execute_monday_item_update(payload: dict[str, Any]) -> dict[str, Any]:
    item_id, status = str(payload.get("item_id") or "item_0"), str(payload.get("status") or "Updated")
    return _record_exec("monday_item_update", item_id, {"updated": True, "item_id": item_id, "status": status}, compensating_action="revert_monday_item", rollback_meta={"previous_status": payload.get("previous_status")})


def execute_hubspot_task_create(payload: dict[str, Any]) -> dict[str, Any]:
    deal_id, subject = str(payload.get("deal_id") or "deal_0"), str(payload.get("subject") or "Follow up with prospect")
    return _record_exec("hubspot_task_create", deal_id, {"created": True, "deal_id": deal_id, "subject": subject}, compensating_action="delete_hubspot_task")


def execute_canva_design_edit(payload: dict[str, Any]) -> dict[str, Any]:
    design_id = str(payload.get("design_id") or "design_mock")
    return _record_exec("canva_design_edit", design_id, {"edited": True, "design_id": design_id, "changes": dict(payload.get("changes") or {})}, compensating_action="restore_canva_revision")


def execute_slack_post_message(payload: dict[str, Any]) -> dict[str, Any]:
    channel, text = str(payload.get("channel") or "#general"), str(payload.get("text") or "")
    return _record_exec("slack_post_message", channel, {"sent": True, "channel": channel, "text_preview": text[:160]}, compensating_action="delete_slack_message", rollback_meta={"channel": channel})


def execute_whatsapp_send_message(payload: dict[str, Any]) -> dict[str, Any]:
    to, text = str(payload.get("to") or "+972500000000"), str(payload.get("text") or "")
    return _record_exec("whatsapp_send_message", to, {"sent": True, "to": to, "text_preview": text[:160]}, reversible=False, rollback_meta={"reason": "Delivered WhatsApp messages cannot be recalled"})


def execute_ha_sensitive_action(payload: dict[str, Any]) -> dict[str, Any]:
    entity, act = str(payload.get("entity_id") or "lock.front_door"), str(payload.get("action") or "unlock")
    return _record_exec("ha_sensitive_action", entity, {"applied": True, "entity_id": entity, "action": act, "is_sensitive": True}, compensating_action="ha_revert_sensitive_action", rollback_meta={"entity_id": entity})


def execute_zapier_trigger_action(payload: dict[str, Any]) -> dict[str, Any]:
    zap = str(payload.get("zap_name") or payload.get("action_id") or "custom_zap")
    return _record_exec("zapier_trigger_action", zap, {"triggered": True, "zap_name": zap, "params": dict(payload.get("params") or {})}, reversible=False, rollback_meta={"reason": "External Zapier/Make workflows require manual compensation"})


def execute_stripe_create_refund(payload: dict[str, Any]) -> dict[str, Any]:
    charge_id, amount, cur = str(payload.get("charge_id") or "ch_mock_001"), float(payload.get("amount") or 0.0), str(payload.get("currency") or "ILS")
    return _record_exec("stripe_create_refund", charge_id, {"refunded": True, "charge_id": charge_id, "amount": amount, "currency": cur}, reversible=False, rollback_meta={"reason": "Stripe refunds are irreversible financial mutations"})


def execute_stripe_cancel_subscription(payload: dict[str, Any]) -> dict[str, Any]:
    sub_id = str(payload.get("subscription_id") or "sub_mock_001")
    return _record_exec("stripe_cancel_subscription", sub_id, {"canceled": True, "subscription_id": sub_id, "reason": str(payload.get("reason") or "")}, reversible=False, rollback_meta={"reason": "Canceled Stripe subscriptions require re-subscription"})


def build_phase8_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a structured dry-run preview for any Phase 8 write action."""
    target = str(
        payload.get("to") or payload.get("channel") or payload.get("entity_id")
        or payload.get("charge_id") or payload.get("subscription_id") or payload.get("zap_name")
        or payload.get("design_id") or payload.get("item_id") or payload.get("deal_id")
        or payload.get("table") or payload.get("path") or payload.get("title") or action_type
    )
    return {
        "kind": "phase8_lifeops",
        "action_type": action_type,
        "target": target,
        "payload_keys": sorted(str(k) for k in payload.keys()),
        "summary_line": f"[Phase 8 Dry-Run] {action_type} -> {target}",
    }


PHASE8_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "notion_page_create": execute_notion_page_create,
    "obsidian_note_create": execute_obsidian_note_create,
    "todoist_task_create": execute_todoist_task_create,
    "airtable_record_create": execute_airtable_record_create,
    "canva_export_design": execute_canva_export_design,
    "canva_create_design": execute_canva_create_design,
    "spotify_playback_control": execute_spotify_playback_control,
    "ha_scene_safe": execute_ha_scene_safe,
    "monday_item_update": execute_monday_item_update,
    "hubspot_task_create": execute_hubspot_task_create,
    "canva_design_edit": execute_canva_design_edit,
    "slack_post_message": execute_slack_post_message,
    "whatsapp_send_message": execute_whatsapp_send_message,
    "ha_sensitive_action": execute_ha_sensitive_action,
    "zapier_trigger_action": execute_zapier_trigger_action,
    "stripe_create_refund": execute_stripe_create_refund,
    "stripe_cancel_subscription": execute_stripe_cancel_subscription,
}

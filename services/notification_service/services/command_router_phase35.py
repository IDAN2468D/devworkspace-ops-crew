"""Phase 35A–35E: Slash-command dispatcher for /subs, /trip, /billing, /car, /meet."""

from __future__ import annotations

from typing import Any

from services.notification_service.services import (
    autopilot_commands,
    billing_commands,
    brain_commands,
    browse_commands,
    car_commands,
    crm_commands,
    il_bills_commands,
    k8s_commands,
    mcp_broker_commands,
    meet_commands,
    oref_commands,
    slo_commands,
    subs_commands,
    trip_commands,
)

PHASE35_COMMANDS: frozenset[str] = frozenset({"/subs", "/trip", "/billing", "/car", "/meet", "/autopilot", "/browse", "/k8s", "/crm", "/mcp", "/bills", "/brain", "/oref", "/slo"})
PHASE35_HELP_LINES: str = "\n".join([
    subs_commands.SUBS_HELP_LINE,
    trip_commands.TRIP_HELP_LINE,
    billing_commands.BILLING_HELP_LINE,
    car_commands.CAR_HELP_LINE,
    meet_commands.MEET_HELP_LINE,
    autopilot_commands.AUTOPILOT_HELP_LINE,
    browse_commands.BROWSE_HELP_LINE,
    k8s_commands.K8S_HELP_LINE,
    crm_commands.CRM_HELP_LINE,
    mcp_broker_commands.MCP_HELP_LINE,
    il_bills_commands.IL_BILLS_HELP_LINE,
    brain_commands.BRAIN_HELP_LINE,
    oref_commands.OREF_HELP_LINE,
    slo_commands.SLO_HELP_LINE,
])


async def handle_phase35_command(
    cmd: str,
    chat_id: str,
    args: str,
    send_safe: Any,
    *,
    user_role: str = "viewer",
    user_id: int | str | None = None,
    requested_by: str = "telegram_user",
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Route a Phase 35/36 slash command to its dedicated Telegram handler."""
    if cmd == "/slo":
        return await slo_commands.handle_slo_command(
            chat_id, args, user_role=user_role, user_id=user_id,
            requested_by=requested_by, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/oref":
        return await oref_commands.handle_oref_command(
            chat_id, args, user_role=user_role, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/brain":
        return await brain_commands.handle_brain_command(
            chat_id, args, user_role=user_role, user_id=user_id,
            requested_by=requested_by, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/bills":
        return await il_bills_commands.handle_il_bills_command(
            chat_id, args, user_role=user_role, user_id=user_id,
            requested_by=requested_by, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/mcp":
        return await mcp_broker_commands.handle_mcp_command(
            chat_id, args, user_role=user_role, user_id=user_id, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/crm":
        return await crm_commands.handle_crm_command(
            chat_id, args, user_role=user_role, user_id=user_id, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/k8s":
        return await k8s_commands.handle_k8s_command(
            chat_id, args, user_role=user_role, user_id=user_id, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/browse":
        return await browse_commands.handle_browse_command(
            chat_id, args, user_role=user_role, user_id=user_id, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/autopilot":
        return await autopilot_commands.handle_autopilot_command(
            chat_id, args, user_role=user_role, user_id=user_id,
            requested_by=requested_by, tenant_id=tenant_id, send_fn=send_safe,
        )
    if cmd == "/subs":
        return await subs_commands.handle_subs_command(
            chat_id, args, tenant_id=tenant_id, user_role=user_role, send_fn=send_safe,
        )
    if cmd == "/trip":
        return await trip_commands.handle_trip_command(
            chat_id, args, tenant_id=tenant_id, user_role=user_role, send_fn=send_safe,
        )
    if cmd == "/billing":
        return await billing_commands.handle_billing_command(
            chat_id, args, tenant_id=tenant_id, user_role=user_role, requested_by=requested_by, send_fn=send_safe,
        )
    if cmd == "/car":
        return await car_commands.handle_car_command(
            chat_id, args, tenant_id=tenant_id, user_role=user_role, send_fn=send_safe,
        )
    if cmd == "/meet":
        return await meet_commands.handle_meet_command(
            chat_id, args, tenant_id=tenant_id, user_role=user_role, send_fn=send_safe,
        )
    await send_safe(chat_id, f"⚠️ פקודת Phase 35 לא מוכרת `{cmd}`.\n{PHASE35_HELP_LINES}")
    return {"ok": False, "source": "telegram", "type": "unknown_phase35", "status_code": 400}


__all__ = ["PHASE35_COMMANDS", "PHASE35_HELP_LINES", "handle_phase35_command"]

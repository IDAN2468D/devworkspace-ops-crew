"""Execution engine for Smart Routines & Context Macros (dry-run preview & live runner)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from services.local_pc_bridge.app_catalog import DEFAULT_ALLOWED_APPS
from services.mcp_server_service.tools_pc_bridge import (
    InMemoryPCBridgeClient,
    PCBridgeClient,
    PCBridgeClientProtocol,
)
from services.notification_service.services.dispatcher import settings
from services.notification_service.services.il_commands import handle_il_command
from services.notification_service.services.macro_catalog import (
    classify_step_risk,
    load_macro_catalog,
    validate_step_allowlist,
)
from services.notification_service.services.pc_actions import HitlEnqueuer, handle_pc_open
from services.notification_service.services.phone_bridge import (
    PhoneBridgeClientProtocol,
    parse_allowed_android_apps,
)
from services.notification_service.services.phone_commands import _handle_phone_open
from services.notification_service.services.weather_command import handle_weather_command
from shared.events_topics import TOPIC_MACRO_EXECUTED
from shared.schemas_macro import MacroDefinition, MacroRunReport, MacroStepOutcome, MacroStepSpec

logger = logging.getLogger(__name__)
ContextStepFn = Callable[[str, str], Awaitable[dict[str, Any]]]


def _resolve_pc_client(client: PCBridgeClientProtocol | None) -> PCBridgeClientProtocol:
    if client is not None:
        return client
    if settings.pc_bridge_enabled and settings.pc_bridge_secret:
        return PCBridgeClient(settings.pc_bridge_url, settings.pc_bridge_secret)
    return InMemoryPCBridgeClient()


async def _publish_macro_event(event_bus: Any | None, report: MacroRunReport) -> bool:
    bus = event_bus
    if bus is None:
        try:
            from services.notification_service import main as notif_main

            bus = getattr(notif_main, "event_bus", None)
        except Exception:
            bus = None
    if bus is None or not hasattr(bus, "publish"):
        return False
    try:
        await bus.publish(
            topic=TOPIC_MACRO_EXECUTED,
            event_type=TOPIC_MACRO_EXECUTED,
            key=report.tenant_id,
            payload=report.model_dump(mode="json"),
        )
        return True
    except Exception as exc:
        logger.warning("Failed publishing %s event: %s", TOPIC_MACRO_EXECUTED, exc)
        return False


def preview_macro(
    macro_name: str,
    *,
    catalog: dict[str, MacroDefinition] | None = None,
    pc_allowed: set[str] | None = None,
    phone_allowed: dict[str, str] | None = None,
    requested_by: str = "system",
    tenant_id: str = "default",
) -> MacroRunReport | None:
    """Return a zero-side-effect dry-run MacroRunReport (or None if macro does not exist)."""
    macros = catalog if catalog is not None else load_macro_catalog(settings.macro_catalog_json)
    macro = macros.get((macro_name or "").strip().lower())
    if macro is None:
        return None
    allowed_pc = pc_allowed if pc_allowed is not None else set(DEFAULT_ALLOWED_APPS.keys())
    allowed_phone = phone_allowed if phone_allowed is not None else parse_allowed_android_apps(settings.phone_allowed_apps)
    outcomes: list[MacroStepOutcome] = []
    blocked = 0
    for idx, step in enumerate(macro.steps, start=1):
        risk, req_hitl = classify_step_risk(step)
        is_ok, err = validate_step_allowlist(step, pc_allowed=allowed_pc, phone_allowed=allowed_phone)
        blocked += 0 if is_ok else 1
        outcomes.append(
            MacroStepOutcome(
                index=idx, kind=step.kind, target=step.target, label=step.label or step.kind,
                risk_level=risk, requires_hitl=req_hitl,
                status="dry_run" if is_ok else "blocked", detail="preview_ready" if is_ok else err,
            )
        )
    return MacroRunReport(
        ok=blocked == 0, macro_name=macro.name, description=macro.description, mode="dry_run",
        requested_by=requested_by, tenant_id=tenant_id, total_steps=len(outcomes), blocked=blocked, steps=outcomes,
    )


async def _execute_step(
    idx: int, step: MacroStepSpec, *, chat_id: str, requested_by: str, tenant_id: str,
    pc_allowed: set[str], phone_allowed: dict[str, str], pc_client: PCBridgeClientProtocol,
    phone_client: PhoneBridgeClientProtocol | None, hitl_enqueuer: HitlEnqueuer | None,
    send_fn: Any, weather_fn: ContextStepFn | None, il_fn: ContextStepFn | None,
) -> MacroStepOutcome:
    risk, req_hitl = classify_step_risk(step)
    allowed_ok, err = validate_step_allowlist(step, pc_allowed=pc_allowed, phone_allowed=phone_allowed)
    if not allowed_ok:
        return MacroStepOutcome(
            index=idx, kind=step.kind, target=step.target, label=step.label or step.kind,
            risk_level=risk, requires_hitl=req_hitl, status="blocked", detail=err,
        )
    if step.kind == "pc_open":
        res = await handle_pc_open(chat_id, step.target, requested_by=requested_by, tenant_id=tenant_id, send_fn=send_fn, hitl_enqueuer=hitl_enqueuer)
        ok = bool(res.get("ok"))
        return MacroStepOutcome(
            index=idx, kind=step.kind, target=step.target, label=step.label or step.target,
            risk_level=risk, requires_hitl=True, status="pending_hitl" if ok else "failed",
            detail="queued_for_hitl" if ok else str(res.get("error") or "pc_open_failed"), action_id=res.get("action_id"),
        )
    if step.kind == "pc_status":
        try:
            stats = await pc_client.get_stats()
            detail = f"CPU {stats.get('cpu_percent', 0)}% | RAM {stats.get('ram_percent', 0)}% | Free {stats.get('disk_free_gb', 0)}GB"
            return MacroStepOutcome(index=idx, kind=step.kind, label=step.label or "PC status", status="ok", detail=detail, extra=stats)
        except Exception as exc:
            return MacroStepOutcome(index=idx, kind=step.kind, label=step.label or "PC status", status="failed", detail=str(exc))
    if step.kind == "phone_open":
        res = await _handle_phone_open(chat_id, step.target, allowed=phone_allowed, requested_by=requested_by, bridge_client=phone_client, send_fn=send_fn)
        ok = bool(res.get("ok"))
        return MacroStepOutcome(
            index=idx, kind=step.kind, target=step.target, label=step.label or step.target, risk_level=risk,
            status="ok" if ok else "failed", detail=str(res.get("mode") or "webhook") if ok else str(res.get("error") or "phone_open_failed"),
        )
    if step.kind == "weather":
        res = await (weather_fn(chat_id, step.target) if weather_fn else handle_weather_command(chat_id, step.target))
        ok = bool(res.get("ok"))
        return MacroStepOutcome(index=idx, kind=step.kind, target=step.target, label=step.label or "Weather", status="ok" if ok else "failed", detail="weather_sent" if ok else str(res.get("error") or "weather_failed"))
    if step.kind == "shelter_routine":
        from services.notification_service.services.oref_shelter_macro import (
            execute_shelter_routine,
        )

        res = await execute_shelter_routine(dry_run=not settings.oref_shelter_macro_enabled)
        st = "dry_run" if res.get("skipped") else ("ok" if res.get("ok") else "failed")
        return MacroStepOutcome(
            index=idx, kind=step.kind, target=step.target, label=step.label or "Shelter routine",
            risk_level=risk, requires_hitl=req_hitl, status=st,
            detail=str(res.get("reason") or res.get("status") or "shelter_routine"), extra=res,
        )
    res = await (il_fn(chat_id, step.target) if il_fn else handle_il_command(chat_id, f"transit {step.target}".strip(), send_fn=send_fn))
    ok = bool(res.get("ok"))
    return MacroStepOutcome(index=idx, kind=step.kind, target=step.target, label=step.label or "IL Transit", status="ok" if ok else "failed", detail="transit_sent" if ok else str(res.get("error") or "il_failed"))


async def run_macro(
    macro_name: str, *, chat_id: str, requested_by: str, tenant_id: str = "default",
    catalog: dict[str, MacroDefinition] | None = None, pc_allowed: set[str] | None = None,
    phone_allowed: dict[str, str] | None = None, pc_client: PCBridgeClientProtocol | None = None,
    phone_client: PhoneBridgeClientProtocol | None = None, hitl_enqueuer: HitlEnqueuer | None = None,
    event_bus: Any | None = None, send_fn: Any = None,
    weather_fn: ContextStepFn | None = None, il_fn: ContextStepFn | None = None,
) -> MacroRunReport | None:
    """Execute a named macro step-by-step with allowlist, HITL, and Kafka audit guarantees."""
    macros = catalog if catalog is not None else load_macro_catalog(settings.macro_catalog_json)
    macro = macros.get((macro_name or "").strip().lower())
    if macro is None:
        return None
    allowed_pc = pc_allowed if pc_allowed is not None else set(DEFAULT_ALLOWED_APPS.keys())
    allowed_phone = phone_allowed if phone_allowed is not None else parse_allowed_android_apps(settings.phone_allowed_apps)
    resolved_pc = _resolve_pc_client(pc_client)
    outcomes = [
        await _execute_step(
            idx, step, chat_id=chat_id, requested_by=requested_by, tenant_id=tenant_id,
            pc_allowed=allowed_pc, phone_allowed=allowed_phone, pc_client=resolved_pc,
            phone_client=phone_client, hitl_enqueuer=hitl_enqueuer, send_fn=send_fn,
            weather_fn=weather_fn, il_fn=il_fn,
        )
        for idx, step in enumerate(macro.steps, start=1)
    ]
    succeeded = sum(1 for o in outcomes if o.status == "ok")
    pending = sum(1 for o in outcomes if o.status == "pending_hitl")
    blocked = sum(1 for o in outcomes if o.status == "blocked")
    failed = sum(1 for o in outcomes if o.status == "failed")
    report = MacroRunReport(
        ok=(failed == 0 and blocked == 0), macro_name=macro.name, description=macro.description,
        mode="live", requested_by=requested_by, tenant_id=tenant_id, total_steps=len(outcomes),
        succeeded=succeeded, pending_hitl=pending, blocked=blocked, failed=failed, steps=outcomes,
    )
    report.event_published = await _publish_macro_event(event_bus, report)
    return report

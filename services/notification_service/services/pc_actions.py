"""Telegram /pc action helpers: open apps, list files, governed PS aliases & admin resolution."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

import httpx

from services.local_pc_bridge.config import DEFAULT_ALLOWED_APPS, DEFAULT_ALLOWED_PS_ALIASES
from services.local_pc_bridge.security_guard import validate_powershell_alias
from services.mcp_server_service.tools_pc_bridge import PCBridgeClientProtocol
from services.notification_service.channels import build_telegram_payload
from services.notification_service.services.dispatcher import settings
from services.notification_service.services.voice_call_handler import is_voice_user_authorized
from services.notification_service.telegram_ui import format_hitl_card
from shared.rbac import Role, parse_role

logger = logging.getLogger(__name__)
HitlEnqueuer = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def resolve_pc_admin_role(
    user_role: str | Role,
    *,
    chat_id: str,
    user_id: int | str | None = None,
) -> Role:
    """Grant ADMIN for /pc stop only to explicit admins or allowlisted user ids (never by chat alone)."""
    parsed = parse_role(user_role, default=Role.VIEWER)
    if parsed is Role.ADMIN:
        return Role.ADMIN
    if user_id is not None and is_voice_user_authorized(user_id, settings.telegram_allowed_user_ids):
        return Role.ADMIN
    return parsed


async def _enqueue_hitl(hitl_payload: dict[str, Any], *, hitl_enqueuer: HitlEnqueuer | None = None) -> dict[str, Any]:
    if hitl_enqueuer is not None:
        return await hitl_enqueuer(hitl_payload)
    url = f"{settings.hitl_service_url.rstrip('/')}/api/v1/hitl/enqueue"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, json=hitl_payload)
        resp.raise_for_status()
        return resp.json()


async def _fetch_allowed_roots() -> list[str]:
    if not (settings.pc_bridge_enabled and settings.pc_bridge_url):
        return ["C:/Users/dev/Downloads", "C:/Users/dev/Desktop"]
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.pc_bridge_url.rstrip('/')}/health")
            resp.raise_for_status()
            return [str(p) for p in (resp.json().get("allowed_roots") or [])]
    except Exception:
        return []


def _resolve_folder_alias(raw_root: str, allowed_roots: list[str]) -> str:
    clean = (raw_root or "downloads").strip()
    low = clean.lower()
    if low in ("downloads", "download", "הורדות"):
        return next((r for r in allowed_roots if r.lower().endswith("downloads")), clean)
    if low in ("desktop", "שולחן עבודה"):
        return next((r for r in allowed_roots if r.lower().endswith("desktop")), clean)
    if low in ("workspace", "repo", "project", "פרויקט"):
        return next((r for r in allowed_roots if "devworkspace" in r.lower()), allowed_roots[-1] if allowed_roots else clean)
    return clean


async def handle_pc_files(
    chat_id: str,
    raw_root: str,
    *,
    client: PCBridgeClientProtocol,
    send_fn: Any,
) -> dict[str, Any]:
    roots = await _fetch_allowed_roots()
    target = _resolve_folder_alias(raw_root, roots)
    try:
        res = await client.list_files(target, pattern="*", max_entries=20)
        parsed = json.loads(res.get("stdout") or "{}")
    except Exception as exc:
        logger.warning("pc_files failed for %s: %s", target, exc)
        await send_fn(chat_id, "⚠️ לא ניתן לקרוא את התיקייה המבוקשת כרגע.")
        return {"ok": False, "source": "telegram", "type": "pc_files", "error": "pc_files_failed"}
    entries = parsed.get("entries") or []
    lines = [f"📁 **קבצים ב-`{parsed.get('root', target)}` ({len(entries)})**"]
    for item in entries[:15]:
        icon = "📂" if item.get("is_dir") else "📄"
        lines.append(f"• {icon} `{item.get('name', '?')}`")
    if not entries:
        lines.append("• (תיקייה ריקה)")
    await send_fn(chat_id, "\n".join(lines))
    return {"ok": True, "source": "telegram", "type": "pc_files", "count": len(entries), "root": parsed.get("root", target)}


async def handle_pc_open(
    chat_id: str,
    raw_app: str,
    *,
    requested_by: str,
    tenant_id: str,
    send_fn: Any,
    hitl_enqueuer: HitlEnqueuer | None = None,
) -> dict[str, Any]:
    app_key = (raw_app or "").strip().lower()
    if app_key not in DEFAULT_ALLOWED_APPS:
        allowed = ", ".join(f"`{k}`" for k in sorted(DEFAULT_ALLOWED_APPS))
        await send_fn(chat_id, f"⚠️ אפליקציה לא מורשית `{app_key or '(ריק)'}`. מאושרות: {allowed}")
        return {"ok": False, "status_code": 403, "source": "telegram", "type": "pc_open", "error": "app_not_allowed"}
    preview = f"[PC Live] Launch app '{app_key}' ({DEFAULT_ALLOWED_APPS[app_key]}; executes on the local PC after HITL approval)"
    hitl_body = {
        "agent_name": "TelegramPCController",
        "action_type": "pc_app_launch",
        "summary": f"פתיחת האפליקציה '{app_key}' במחשב המקומי",
        "tenant_id": tenant_id,
        "auto_approve": False,
        "payload": {"app_name": app_key, "args": [], "requested_by": requested_by, "dry_run_preview": preview},
    }
    try:
        hitl_resp = await _enqueue_hitl(hitl_body, hitl_enqueuer=hitl_enqueuer)
    except Exception as exc:
        logger.warning("Failed to enqueue pc_app_launch HITL: %s", exc)
        await send_fn(chat_id, f"⚠️ שגיאה בהגשת בקשת HITL לפתיחת `{app_key}`.")
        return {"ok": False, "status_code": 502, "source": "telegram", "type": "pc_open", "error": "hitl_enqueue_failed"}
    action_id = str(hitl_resp.get("action_id") or f"pc_{uuid4().hex[:8]}")
    card = format_hitl_card(action_id=action_id, agent_name="TelegramPCController", action_type="pc_app_launch", summary=hitl_body["summary"], dry_run_preview=preview)
    kb = build_telegram_payload(chat_id=chat_id, text=card, action_id=action_id, include_edit=False).get("reply_markup")
    await send_fn(chat_id, card, reply_markup=kb)
    return {"ok": True, "status_code": 202, "source": "telegram", "type": "pc_open", "app_name": app_key, "action_id": action_id, "risk_level": "MEDIUM"}


async def handle_pc_run(
    chat_id: str,
    raw_alias: str,
    *,
    requested_by: str,
    tenant_id: str,
    send_fn: Any,
    hitl_enqueuer: HitlEnqueuer | None = None,
) -> dict[str, Any]:
    alias_token = (raw_alias or "").strip()
    try:
        clean_alias = validate_powershell_alias(alias_token, (), DEFAULT_ALLOWED_PS_ALIASES)
    except PermissionError as exc:
        allowed = ", ".join(f"`{k}`" for k in sorted(DEFAULT_ALLOWED_PS_ALIASES))
        await send_fn(chat_id, f"⛔ נחסם: `{exc}`\n• Aliases מאושרים: {allowed}")
        return {"ok": False, "status_code": 403, "source": "telegram", "type": "pc_run", "error": str(exc)}
    preview = f"[PC CRITICAL Live] Run PowerShell alias '{clean_alias}' (shell=False, timeout=30s; executes on the local PC after HITL approval)"
    hitl_body = {
        "agent_name": "TelegramPCController",
        "action_type": "pc_powershell_run",
        "summary": f"CRITICAL: הרצת PowerShell alias '{clean_alias}' במחשב המקומי",
        "tenant_id": tenant_id,
        "auto_approve": False,
        "payload": {
            "command_alias": clean_alias,
            "args": [],
            "timeout_seconds": 30,
            "dry_run_preview": preview,
            "rollback_plan": "Governed non-destructive alias logged to cryptographic audit ledger",
            "requested_by": requested_by,
        },
    }
    try:
        hitl_resp = await _enqueue_hitl(hitl_body, hitl_enqueuer=hitl_enqueuer)
    except Exception as exc:
        logger.warning("Failed to enqueue pc_powershell_run HITL: %s", exc)
        await send_fn(chat_id, f"⚠️ שגיאה בהגשת בקשת HITL עבור `{clean_alias}`.")
        return {"ok": False, "status_code": 502, "source": "telegram", "type": "pc_run", "error": "hitl_enqueue_failed"}
    action_id = str(hitl_resp.get("action_id") or f"pc_{uuid4().hex[:8]}")
    card = format_hitl_card(action_id=action_id, agent_name="TelegramPCController", action_type="pc_powershell_run", summary=hitl_body["summary"], dry_run_preview=preview)
    kb = build_telegram_payload(chat_id=chat_id, text=card, action_id=action_id, include_edit=False).get("reply_markup")
    await send_fn(chat_id, card, reply_markup=kb)
    return {"ok": True, "status_code": 202, "source": "telegram", "type": "pc_run", "command_alias": clean_alias, "action_id": action_id, "risk_level": "CRITICAL"}

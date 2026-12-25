"""Phase 31: Telegram `/tenant` and `/vault` command handlers (Zero-Plaintext + HITL)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from services.mcp_server_service.tools_saas_tenant import saas_tenant_provision, saas_vault_manage
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe

logger = logging.getLogger(__name__)
TENANT_HELP_LINE = (
    "- `/tenant [create <slug> <name> | info <tenant_id> | invite <tenant_id> <email> [role]]` "
    "ו-`/vault [list <tenant_id> | rotate <tenant_id> <provider>]` — ניהול SaaS Tenants ו-BYOK Vault"
)
_WRITE_ROLES = frozenset({"developer", "admin"})
_HITL_POLICY = "saas_secret_rotate"


async def _safe_call(fn: Any, chat_id: str, sender: Any, cmd_type: str, **kwargs: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    try:
        return fn(**kwargs), None
    except Exception as exc:
        logger.exception("Telegram command '%s' failed: %s", cmd_type, exc)
        await sender(chat_id, f"❌ שגיאה פנימית בפקודה `{cmd_type}`: `{type(exc).__name__}` — בדוק לוגי `notification-service`.")
        return None, {"ok": False, "source": "telegram", "type": cmd_type, "status_code": 500, "error": type(exc).__name__}


async def _enqueue_vault_rotate_hitl(
    tenant_id: str, provider: str, approval_id: str, *, requested_by: str, hitl_service_url: str | None
) -> tuple[str, str]:
    body = {
        "agent_name": "TelegramVaultCommand", "action_type": _HITL_POLICY,
        "summary": f"Rotate BYOK secret '{provider}' (tenant={tenant_id})",
        "auto_approve": False, "risk_level": "HIGH", "tenant_id": "default",
        "payload": {"tenant_id": tenant_id, "provider": provider, "operation": "rotate", "requested_by": requested_by},
    }
    if not hitl_service_url:
        return approval_id, "dry_run"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{hitl_service_url.rstrip('/')}/api/v1/hitl/enqueue", json=body, headers={"X-Tenant-ID": "default"}
            )
            resp.raise_for_status()
            return str(resp.json().get("action_id") or approval_id), "hitl_enqueued"
    except Exception as exc:
        logger.warning("HITL enqueue fallback for /vault rotate: %s", exc)
        return approval_id, "dry_run"


async def handle_tenant_command(
    chat_id: str, raw_args: str = "", *, user_role: str = "viewer", send_fn: Any | None = None, session_factory: Any = None
) -> dict[str, Any]:
    """Handle Telegram `/tenant create|info|invite` commands via saas_tenant_provision."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    parts = (raw_args or "").strip().split()
    sub = parts[0].lower() if parts else ""

    if sub == "info" and len(parts) >= 2:
        res, err = await _safe_call(saas_tenant_provision, chat_id, sender, "tenant_info", action="get_workspace", tenant_id=parts[1], role=role, session_factory=session_factory)
        if err:
            return err
        if not res.get("ok"):
            await sender(chat_id, f"⛔ שגיאת Tenant (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "source": "telegram", "type": "tenant_info", "status_code": res.get("status_code", 400), "result": res}
        await sender(chat_id, f"🏢 **Workspace `{res['tenant_id']}`** — `{res['name']}` (slug: `{res['slug']}`, plan: `{res['plan_tier']}`, חברים: `{res['member_count']}`)")
        return {"ok": True, "source": "telegram", "type": "tenant_info", "read_only": True, "result": res}

    if sub in ("create", "invite") and role not in _WRITE_ROLES:
        await sender(chat_id, "⛔ פעולת ניהול Tenant מחייבת הרשאת developer או admin.")
        return {"ok": False, "source": "telegram", "type": "tenant_forbidden", "status_code": 403, "error": "forbidden"}

    if sub == "create" and len(parts) >= 3:
        slug, name = parts[1], " ".join(parts[2:])
        res, err = await _safe_call(saas_tenant_provision, chat_id, sender, "tenant_create", action="provision_workspace", name=name, slug=slug, role=role, session_factory=session_factory)
        if err:
            return err
        if not res.get("ok"):
            await sender(chat_id, f"⛔ לא ניתן ליצור Workspace (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "source": "telegram", "type": "tenant_create", "status_code": res.get("status_code", 400), "result": res}
        await sender(chat_id, f"✅ Workspace נוצר: `{res['tenant_id']}` (slug: `{res['slug']}`, plan: `{res['plan_tier']}`).")
        return {"ok": True, "source": "telegram", "type": "tenant_create", "result": res}

    if sub == "invite" and len(parts) >= 3:
        inv_role = parts[3].lower() if len(parts) >= 4 else "developer"
        res, err = await _safe_call(
            saas_tenant_provision, chat_id, sender, "tenant_invite",
            action="propose_invite", tenant_id=parts[1], email=parts[2], invite_role=inv_role, role=role, session_factory=session_factory,
        )
        if err:
            return err
        if not res.get("ok"):
            await sender(chat_id, f"⛔ לא ניתן ליצור הזמנה (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "source": "telegram", "type": "tenant_invite", "status_code": res.get("status_code", 400), "result": res}
        await sender(chat_id, f"✉️ טיוטת הזמנה עבור `{res['email']}` ל-`{res['tenant_id']}` בתפקיד `{res['invite_role']}` (תוקף `72h`).")
        return {"ok": True, "source": "telegram", "type": "tenant_invite", "result": res}

    await sender(chat_id, f"⚠️ שימוש:\n{TENANT_HELP_LINE}")
    return {"ok": False, "source": "telegram", "type": "tenant_usage", "status_code": 400, "error": "invalid_args"}


async def handle_vault_command(
    chat_id: str, raw_args: str = "", *, user_role: str = "viewer", requested_by: str = "telegram_user",
    send_fn: Any | None = None, session_factory: Any = None, hitl_service_url: str | None = None,
) -> dict[str, Any]:
    """Handle Telegram `/vault list|rotate` commands (never accepts/echoes plaintext secrets)."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    parts = (raw_args or "").strip().split()
    sub = parts[0].lower() if parts else ""

    if sub == "list" and len(parts) >= 2:
        res, err = await _safe_call(saas_vault_manage, chat_id, sender, "vault_list", action="list_secrets_metadata", tenant_id=parts[1], role=role, session_factory=session_factory)
        if err:
            return err
        if not res.get("ok"):
            await sender(chat_id, f"⛔ שגיאת Vault (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "source": "telegram", "type": "vault_list", "status_code": res.get("status_code", 400), "result": res}
        items = res.get("secrets") or []
        lines = [f"🔐 **סודות BYOK ממוסכים עבור `{res['tenant_id']}` ({len(items)}, Read-Only):**"]
        lines.extend(f"• `{s['provider']}`: `{s['masked_preview']}` (v{s['key_version']})" for s in items[:10])
        if not items:
            lines.append("(אין סודות שמורים)")
        await sender(chat_id, "\n".join(lines))
        return {"ok": True, "source": "telegram", "type": "vault_list", "read_only": True, "result": res}

    if sub == "rotate" and len(parts) >= 3:
        if len(parts) > 3:
            await sender(chat_id, "🚫 לעולם אל תשלח ערך סוד (plaintext) בטלגרם! השתמש ב-`/vault rotate <tenant_id> <provider>` בלבד.")
            return {"ok": False, "source": "telegram", "type": "vault_rotate", "status_code": 400, "error": "plaintext_secret_blocked"}
        if role not in _WRITE_ROLES:
            await sender(chat_id, "⛔ רוטציית סוד BYOK מחייבת הרשאת developer או admin.")
            return {"ok": False, "source": "telegram", "type": "vault_rotate", "status_code": 403, "error": "forbidden"}
        res, err = await _safe_call(saas_vault_manage, chat_id, sender, "vault_rotate", action="propose_secret_rotate", tenant_id=parts[1], provider=parts[2], role=role, session_factory=session_factory)
        if err:
            return err
        if not res.get("ok"):
            await sender(chat_id, f"⛔ שגיאת Vault (`{res.get('error_code', 'ERROR')}`).")
            return {"ok": False, "source": "telegram", "type": "vault_rotate", "status_code": res.get("status_code", 400), "result": res}
        action_id, mode = await _enqueue_vault_rotate_hitl(
            res["tenant_id"], res["provider"], res["approval_id"], requested_by=requested_by, hitl_service_url=hitl_service_url
        )
        if mode == "hitl_enqueued":
            await sender(
                chat_id,
                f"🛡️ בקשת רוטציית סוד `{res['provider']}` (`{res['tenant_id']}`) הועברה לתור ה-HITL (`{_HITL_POLICY}`, ID: `{action_id}`). כרטיס האישור יגיע מיד.",
            )
            kb: dict[str, Any] | None = None
        else:
            kb = {"inline_keyboard": [[{"text": "Approve", "callback_data": f"approve:{action_id}"}, {"text": "Reject", "callback_data": f"reject:{action_id}"}]]}
            await sender(chat_id, f"🛡️ **בקשת רוטציית סוד `{res['provider']}` (`{res['tenant_id']}`) ממתינה לאישור HITL**\n• מדיניות: `{_HITL_POLICY}` | סיכון: `HIGH` | auto_approve: `false` | ID: `{action_id}`", reply_markup=kb)
        return {
            "ok": True, "source": "telegram", "type": "vault_rotate", "mode": mode, "action_id": action_id,
            "approval_action": _HITL_POLICY, "risk_level": "HIGH", "allow_auto_approve": False,
            "requires_hitl": True, "reply_markup": kb, "result": res,
        }

    await sender(chat_id, f"⚠️ שימוש:\n{TENANT_HELP_LINE}")
    return {"ok": False, "source": "telegram", "type": "vault_usage", "status_code": 400, "error": "invalid_args"}

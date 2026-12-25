"""Phase 35C: Telegram `/billing` command handlers (status, usage, override — admin RBAC)."""

from __future__ import annotations

import logging
from typing import Any

from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.schemas_phase35_billing import PLAN_QUOTAS, PlanTier, TenantEntitlement
from shared.schemas_phase35_subs import mask_pan
from shared.schemas_phase35_vehicle import mask_israeli_id

logger = logging.getLogger(__name__)
BILLING_HELP_LINE = "- `/billing [status | usage | override <tenant_id> <free|pro|enterprise> [סיבה]]` — ניהול מסלולי SaaS ומכסות"
_VALID_PLANS: frozenset[str] = frozenset({"free", "pro", "enterprise"})
_HITL_ACTION = "saas_plan_override"


def _mask(text: str) -> str:
    return mask_israeli_id(mask_pan(text or ""))


def _call_backend(action: str, tenant_id: str, **kwargs: Any) -> dict[str, Any] | None:
    try:
        from services.mcp_server_service.tools_billing import saas_billing_entitlements

        return saas_billing_entitlements(action=action, tenant_id=tenant_id, **kwargs)
    except Exception:
        return None


def _default_entitlement(tenant_id: str) -> dict[str, Any]:
    q = PLAN_QUOTAS["free"]
    return TenantEntitlement(
        tenant_id=tenant_id, plan_tier="free",
        mcp_call_limit=q["mcp_call_limit"], token_limit=q["token_limit"],
        status="active",
    ).model_dump(mode="json")


async def handle_billing_command(
    chat_id: str, raw_args: str = "", *, tenant_id: str = "default",
    user_role: str = "viewer", requested_by: str = "telegram_user", send_fn: Any | None = None,
) -> dict[str, Any]:
    """Dispatch `/billing status|usage|override` enforcing admin-only RBAC on override."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = (user_role or "viewer").strip().lower()
    text = (raw_args or "").strip()
    if not text:
        await sender(chat_id, f"ℹ️ שימוש:\n{BILLING_HELP_LINE}")
        return {"ok": True, "source": "telegram", "type": "billing_help", "read_only": True}
    sub_tok, _, rest = text.partition(" ")
    sub, parts = sub_tok.lower(), rest.split()
    try:
        if sub == "status":
            target = parts[0] if parts else tenant_id
            res = _call_backend("get_status", target, caller_role=role)
            ent = (res if isinstance(res, dict) and res.get("ok") else None) or _default_entitlement(target)
            msg = (
                f"💼 **סטטוס חיוב ומסלול (`{ent.get('tenant_id', target)}`)**\n"
                f"• **מסלול:** `{ent.get('plan_tier', 'free')}` | **סטטוס:** `{ent.get('status', 'active')}`\n"
                f"• **מכסת קריאות MCP:** `{ent.get('mcp_calls_used', 0)}/{ent.get('mcp_call_limit', 100)}`\n"
                f"• **מכסת טוקנים:** `{ent.get('tokens_used', 0)}/{ent.get('token_limit', 100_000)}`"
            )
            await sender(chat_id, _mask(msg))
            return {"ok": True, "source": "telegram", "type": "billing_status", "read_only": True, "entitlement": ent}
        if sub == "usage":
            target = parts[0] if parts else tenant_id
            res = _call_backend("get_usage", target, caller_role=role)
            ent = (res if isinstance(res, dict) and res.get("ok") else None) or _default_entitlement(target)
            calls_used = int(ent.get("mcp_calls_used", 0))
            calls_cap = int(ent.get("mcp_call_limit", 100))
            tok_used = int(ent.get("tokens_used", 0))
            tok_cap = int(ent.get("token_limit", 100_000))
            msg = (
                f"📊 **צריכת משאבים (`{target}`)**\n"
                f"• **קריאות MCP:** `{calls_used}` מתוך `{calls_cap}` (נותרו `{max(0, calls_cap - calls_used)}`)\n"
                f"• **טוקנים:** `{tok_used}` מתוך `{tok_cap}` (נותרו `{max(0, tok_cap - tok_used)}`)"
            )
            await sender(chat_id, _mask(msg))
            return {"ok": True, "source": "telegram", "type": "billing_usage", "read_only": True, "usage": ent}
        if sub == "override":
            if role != "admin":
                await sender(chat_id, "⛔ אין הרשאה: שינוי מסלול ידני (`/billing override`) מותר למשתמשי `admin` בלבד.")
                return {"ok": False, "source": "telegram", "type": "billing_forbidden", "status_code": 403, "error_code": "FORBIDDEN"}
            if len(parts) < 2 or parts[1].lower() not in _VALID_PLANS:
                await sender(chat_id, "⚠️ שימוש: `/billing override <tenant_id> <free|pro|enterprise> [סיבה]`")
                return {"ok": False, "source": "telegram", "type": "billing_invalid", "status_code": 400}
            target_tenant = _mask(parts[0])
            target_plan: PlanTier = parts[1].lower()  # type: ignore[assignment]
            reason = _mask(" ".join(parts[2:])) if len(parts) > 2 else "בקשת admin דרך טלגרם"
            _call_backend("propose_plan_override", target_tenant, target_plan=target_plan, reason=reason, caller_role=role, requested_by=requested_by)
            msg = (
                f"🛡️ **בקשת שינוי מסלול עבור `{target_tenant}` → `{target_plan}` ממתינה לאישור HITL**\n"
                f"• מדיניות: `{_HITL_ACTION}` | סיכון: `HIGH` | auto_approve: `false`"
            )
            await sender(chat_id, msg)
            return {
                "ok": True, "source": "telegram", "type": "billing_override_draft",
                "tenant_id": target_tenant, "target_plan": target_plan,
                "approval_action": _HITL_ACTION, "hitl_required": True, "executed": False, "allow_auto_approve": False,
            }
        await sender(chat_id, f"⚠️ תת-פקודה לא מוכרת `{sub}`.\n{BILLING_HELP_LINE}")
        return {"ok": False, "source": "telegram", "type": "billing_invalid", "status_code": 400}
    except Exception as exc:
        logger.warning("Telegram /billing command failed (%s): %s", sub, exc)
        await sender(chat_id, f"⚠️ שירות החיוב והמכסות אינו זמין כרגע (`{type(exc).__name__}`). נסה שוב בעוד רגע.")
        return {"ok": False, "source": "telegram", "type": "billing_error", "status_code": 503}


__all__ = ["BILLING_HELP_LINE", "handle_billing_command"]

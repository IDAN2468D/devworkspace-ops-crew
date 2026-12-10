"""Telegram /approve_low command handler and inline Batch Approve button builder."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from services.notification_service.services.dispatcher import resolve_hook, settings
from services.notification_service.services.telegram_client import _telegram_send_safe

logger = logging.getLogger(__name__)

BATCH_APPROVE_CALLBACK = "batch_approve:low"
BatchCaller = Callable[..., Awaitable[dict[str, Any]]]
SendFn = Callable[[str, str], Awaitable[None]]


def build_batch_approve_keyboard(pending_low_count: int = 0) -> dict[str, Any]:
    """Build a Telegram inline_keyboard with a Batch Approve button for LOW-risk actions."""
    label = (
        f"✅ אשר הכל (LOW: {pending_low_count})"
        if pending_low_count > 0
        else "✅ אשר את כל פעולות LOW"
    )
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": BATCH_APPROVE_CALLBACK}],
        ]
    }


def _parse_action_ids(raw_args: str) -> list[str] | None:
    tokens = [tok.strip() for tok in raw_args.replace(",", " ").split() if tok.strip()]
    return tokens or None


async def call_batch_approve(
    *,
    tenant_id: str = "default",
    action_ids: list[str] | None = None,
    note: str = "Approved via Telegram /approve_low",
    hitl_service_url: str | None = None,
) -> dict[str, Any]:
    """POST /hitl/actions/batch-approve on hitl-service for LOW-risk pending actions."""
    base_url = (hitl_service_url or settings.hitl_service_url).rstrip("/")
    url = f"{base_url}/hitl/actions/batch-approve"
    body: dict[str, Any] = {"tenant_id": tenant_id, "note": note}
    if action_ids:
        body["action_ids"] = action_ids
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, json=body, headers={"X-Tenant-ID": tenant_id})
        resp.raise_for_status()
        return dict(resp.json())


async def handle_approve_low_command(
    chat_id: str,
    *,
    tenant_id: str = "default",
    args: str = "",
    send_fn: SendFn | None = None,
    batch_caller: BatchCaller | None = None,
) -> dict[str, Any]:
    """Execute /approve_low [id1 id2 ...] and report approved/skipped summary to Telegram."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    caller = batch_caller or call_batch_approve
    action_ids = _parse_action_ids(args)

    try:
        result = await caller(tenant_id=tenant_id, action_ids=action_ids)
    except Exception as exc:
        logger.warning("Batch approve LOW failed for chat '%s': %s", chat_id, exc)
        await sender(chat_id, f"⚠️ שגיאה באישור קבוצתי של פעולות LOW: {exc}")
        return {"ok": False, "source": "telegram", "type": "batch_approve_low", "error": str(exc)}

    approved_count = int(result.get("approved_count", 0))
    skipped_count = int(result.get("skipped_count", 0))
    approved_ids = list(result.get("approved_ids") or [])

    if approved_count == 0:
        msg = f"ℹ️ לא נמצאו פעולות LOW ממתינות לאישור (דולגו: {skipped_count})."
    else:
        ids_preview = ", ".join(f"`{aid}`" for aid in approved_ids[:10])
        msg = (
            f"✅ אושרו ובוצעו **{approved_count}** פעולות בסיכון LOW "
            f"(דולגו: {skipped_count}).\n• מזהים: {ids_preview}"
        )
    await sender(chat_id, msg)
    return {
        "ok": True,
        "source": "telegram",
        "type": "batch_approve_low",
        "tenant_id": tenant_id,
        "approved_count": approved_count,
        "skipped_count": skipped_count,
        "approved_ids": approved_ids,
        "response": result,
    }


async def handle_batch_approve_callback(
    chat_id: str,
    callback_data: str,
    *,
    tenant_id: str = "default",
    send_fn: SendFn | None = None,
    batch_caller: BatchCaller | None = None,
) -> dict[str, Any]:
    """Handle Telegram inline button callback 'batch_approve:low'."""
    if callback_data.strip() != BATCH_APPROVE_CALLBACK:
        return {"ok": False, "source": "telegram", "type": "batch_approve_low", "error": "invalid_callback"}
    return await handle_approve_low_command(
        chat_id, tenant_id=tenant_id, send_fn=send_fn, batch_caller=batch_caller
    )

"""Telegram `/drop list | push <file> <b64> [--index] | pull <file>` handler (admin only)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from services.local_pc_bridge.file_relay_executors import (
    list_drop_files,
    read_drop_file,
    save_drop_file,
)
from services.notification_service.services.dispatcher import resolve_hook
from services.notification_service.services.pc_actions import resolve_pc_admin_role
from services.notification_service.services.telegram_client import _telegram_send_safe
from shared.events_topics import TOPIC_FILE_RELAYED
from shared.rbac import Role
from shared.schemas_file_relay import FileDropResult

logger = logging.getLogger(__name__)
DROP_HELP_LINE = "- `/drop [list | push <name> <b64> [--index] | pull <name>]` — העברת קבצים מאובטחת (`admin`)"


async def _publish_file_relayed(event_bus: Any | None, res: FileDropResult, *, tenant_id: str) -> bool:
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
            topic=TOPIC_FILE_RELAYED,
            event_type=TOPIC_FILE_RELAYED,
            key=tenant_id,
            payload=res.to_audit_metadata(),
        )
        return True
    except Exception as exc:
        logger.warning("Failed publishing %s: %s", TOPIC_FILE_RELAYED, exc)
        return False


async def handle_drop_command(
    chat_id: str,
    raw_args: str = "",
    *,
    user_role: str | Role = Role.VIEWER,
    user_id: int | str | None = None,
    tenant_id: str = "default",
    drop_root: Path | None = None,
    event_bus: Any | None = None,
    send_fn: Any | None = None,
) -> dict[str, Any]:
    """Handle `/drop` with strict admin RBAC, extension allowlist & metadata-only Kafka audit."""
    sender = send_fn or resolve_hook("_telegram_send_safe", _telegram_send_safe)
    role = resolve_pc_admin_role(user_role, chat_id=chat_id, user_id=user_id)
    if role is not Role.ADMIN:
        await sender(chat_id, f"⛔ גישה נדחתה (403): הפקודה `/drop` מותרת ל-`admin` בלבד (נוכחי: `{role.value}`).")
        return {
            "ok": False, "status_code": 403, "source": "telegram",
            "type": "drop_forbidden", "error": "forbidden_admin_only", "role": role.value,
        }

    tokens = (raw_args or "").strip().split()
    sub = tokens[0].lower() if tokens else ""

    if sub == "list":
        res = list_drop_files(drop_root=drop_root)
        names = ", ".join(f"`{e.filename}`" for e in res.files[:10]) or "(ריק)"
        await sender(chat_id, f"📂 **קבצים בתיקיית Drop ({len(res.files)}):** {names}")
        return {"ok": True, "source": "telegram", "type": "drop_list", "result": res.model_dump(mode="json")}

    if sub == "push" and len(tokens) >= 2:
        filename = tokens[1]
        index_flag = "--index" in tokens[2:]
        b64_data = next((t for t in tokens[2:] if t != "--index"), "")
        res = save_drop_file(
            filename, b64_data, drop_root=drop_root, index_in_rag=index_flag, dry_run=not bool(b64_data),
        )
        if not res.ok:
            await sender(chat_id, f"⛔ העלאת `{filename}` נחסמה (`{res.error}`).")
            return {"ok": False, "status_code": res.status_code, "source": "telegram", "type": "drop_push", "error": res.error}
        res.event_published = await _publish_file_relayed(event_bus, res, tenant_id=tenant_id)
        rag_note = " + אונדקס ב-RAG" if res.indexed else ""
        await sender(chat_id, f"📥 הקובץ `{res.filename}` (`{res.byte_size}B`, SHA `{res.sha256_prefix}`){rag_note} טופל (`{res.status}`).")
        return {"ok": True, "source": "telegram", "type": "drop_push", "result": res.model_dump(mode="json")}

    if sub == "pull" and len(tokens) >= 2:
        filename = tokens[1]
        res = read_drop_file(filename, drop_root=drop_root, dry_run=False, hitl_approved=False)
        if not res.ok:
            await sender(chat_id, f"⛔ משיכת `{filename}` נחסמה (`{res.error}`).")
            return {"ok": False, "status_code": res.status_code, "source": "telegram", "type": "drop_pull", "error": res.error}
        await sender(chat_id, f"🔒 משיכת `{res.filename}` מהמחשב לטלגרם מחייבת אישור **HITL**.")
        return {"ok": True, "source": "telegram", "type": "drop_pull", "result": res.model_dump(mode="json")}

    await sender(chat_id, f"📂 שימוש:\n{DROP_HELP_LINE}")
    return {"ok": False, "status_code": 400, "source": "telegram", "type": "drop_help", "error": "unknown_subcommand"}

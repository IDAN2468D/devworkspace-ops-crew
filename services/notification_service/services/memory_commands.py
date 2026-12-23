"""Phase 21: Telegram `/memory list|search|forget` command handlers (HITL-gated forget)."""

from __future__ import annotations

import logging
import os
import re
from typing import Any
from uuid import uuid4

import httpx

from shared.schemas_phase21 import MemoryQueryRequest

logger = logging.getLogger(__name__)

MEMORY_HELP_LINE = "- `/memory [list | search <שאילתה> | conflicts | forget <fact_id>]` — צפייה וניהול זיכרון ארוך-טווח"
_VALID_CATEGORIES = frozenset({"episodic", "semantic", "procedural", "preference", "decision"})
_SECRET_PAT = re.compile(r"(\b(AIza|sk-|ghp_)[0-9A-Za-z\-_]{16,}\b|Bearer\s+\S+|(password|secret|api_key)\s*[:=]\s*\S+)", re.I)


def _validate_fact_id(fact_id: str) -> str | None:
    clean = (fact_id or "").strip()
    if not clean or len(clean) > 128 or ".." in clean or any(ch in clean for ch in ("/", "\\", "?", "#")):
        return None
    return clean


def _service_url() -> str | None:
    enabled = os.getenv("MEMORY_CONSOLIDATION_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    url = os.getenv("MEMORY_CONSOLIDATION_SERVICE_URL", "").strip()
    return url.rstrip("/") if (enabled and url) else None


def _format_facts(facts: list[dict[str, Any]], heading: str) -> str:
    if not facts:
        return f"{heading}\n(אין עובדות זיכרון תואמות)"
    lines = [heading]
    for f in facts[:10]:
        lines.append(f"• `{f.get('id', '?')}` [{f.get('category', 'semantic')}] {str(f.get('fact_text', ''))[:120]}")
    return "\n".join(lines)


async def _fetch_facts_list(tenant_id: str, category: str | None) -> tuple[list[dict[str, Any]], str]:
    base_url = _service_url()
    if not base_url:
        return [], "offline_fallback"
    params: dict[str, Any] = {"tenant_id": tenant_id, "limit": 20}
    if category:
        params["category"] = category
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(f"{base_url}/api/v1/memory/facts", params=params, headers={"X-Tenant-ID": tenant_id})
        resp.raise_for_status()
        return list(resp.json().get("facts") or []), "live"


async def _search_facts(tenant_id: str, query: str) -> tuple[list[dict[str, Any]], str]:
    base_url = _service_url()
    if not base_url:
        return [], "offline_fallback"
    req = MemoryQueryRequest(tenant_id=tenant_id, query=query, limit=10)
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(f"{base_url}/api/v1/memory/search", json=req.model_dump(mode="json"), headers={"X-Tenant-ID": tenant_id})
        resp.raise_for_status()
        return list(resp.json().get("facts") or []), "live"


async def _enqueue_forget_hitl(fact_id: str, *, tenant_id: str, requested_by: str, hitl_service_url: str | None) -> tuple[str, str]:
    body = {
        "agent_name": "TelegramMemoryCommand",
        "action_type": "memory_forget_fact",
        "summary": f"Forget memory fact '{fact_id}' (tenant={tenant_id})",
        "auto_approve": False,
        "tenant_id": tenant_id,
        "payload": {"fact_id": fact_id, "tenant_id": tenant_id, "reason": "telegram_memory_forget", "requested_by": requested_by},
    }
    if not hitl_service_url:
        return f"mem_hitl_{uuid4().hex[:8]}", "dry_run"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{hitl_service_url.rstrip('/')}/api/v1/hitl/enqueue", json=body, headers={"X-Tenant-ID": tenant_id})
            resp.raise_for_status()
            return str(resp.json().get("action_id") or f"mem_hitl_{uuid4().hex[:8]}"), "hitl_enqueued"
    except Exception as exc:
        logger.warning("HITL enqueue fallback for /memory forget: %s", exc)
        return f"mem_hitl_{uuid4().hex[:8]}", "dry_run"


async def handle_memory_command(
    chat_id: str, args: str, *, user_role: str = "viewer", requested_by: str = "telegram_user",
    tenant_id: str = "default", send_fn: Any = None, hitl_service_url: str | None = None,
) -> dict[str, Any]:
    """Dispatch `/memory list|search|forget` cleanly; `forget` requires dev/admin + HITL confirmation."""
    tokens = (args or "").strip().split(None, 1)
    sub = tokens[0].lower() if tokens else "list"
    rest = tokens[1].strip() if len(tokens) > 1 else ""

    if sub == "list":
        cat = rest.lower() if rest else None
        if cat and cat not in _VALID_CATEGORIES:
            msg = f"⚠️ קטגוריה לא מוכרת '{cat}'. מותר: {', '.join(sorted(_VALID_CATEGORIES))}"
            if send_fn:
                await send_fn(chat_id, msg)
            return {"ok": False, "source": "telegram", "type": "memory_list", "error": "invalid_category"}
        facts, mode = await _fetch_facts_list(tenant_id, cat)
        if send_fn:
            await send_fn(chat_id, _format_facts(facts, f"🧠 זיכרון ארוך-טווח ({len(facts)} עובדות, {mode}):"))
        return {"ok": True, "source": "telegram", "type": "memory_list", "mode": mode, "count": len(facts), "facts": facts}

    if sub == "search":
        if not rest or _SECRET_PAT.search(rest):
            msg = "⚠️ שלח שאילתת חיפוש בטוחה (ללא סודות): `/memory search <טקסט>`"
            if send_fn:
                await send_fn(chat_id, msg)
            return {"ok": False, "source": "telegram", "type": "memory_search", "error": "invalid_query"}
        facts, mode = await _search_facts(tenant_id, rest)
        if send_fn:
            await send_fn(chat_id, _format_facts(facts, f"🔎 תוצאות חיפוש זיכרון '{rest}' ({len(facts)}, {mode}):"))
        return {"ok": True, "source": "telegram", "type": "memory_search", "mode": mode, "query": rest, "count": len(facts), "facts": facts}

    if sub == "conflicts":
        from services.memory_consolidation_service.conflict_inbox import DEFAULT_CONFLICT_INBOX

        digest = DEFAULT_CONFLICT_INBOX.list_conflicts(tenant_id=tenant_id)
        if not digest.conflicts:
            if send_fn:
                await send_fn(chat_id, "🧠 אין סתירות זיכרון פתוחות כרגע.")
            return {"ok": True, "source": "telegram", "type": "memory_conflicts", "open_count": 0, "conflicts": []}
        first = digest.conflicts[0]
        kb = {"inline_keyboard": [[
            {"text": "Keep New", "callback_data": f"mem_resolve:{first.conflict_id}:keep_new"},
            {"text": "Keep Old", "callback_data": f"mem_resolve:{first.conflict_id}:keep_old"},
            {"text": "Forget", "callback_data": f"mem_resolve:{first.conflict_id}:forget"},
        ]]}
        lines = [f"⚖️ **תיבת סתירות זיכרון ({digest.open_count} פתוחות):**"]
        for item in digest.conflicts[:5]:
            lines.append(f"• `{item.conflict_id}` [{item.subject_key}]: ישן=`{item.old_fact_text[:60]}` | חדש=`{item.new_fact_text[:60]}`")
        if send_fn:
            await send_fn(chat_id, "\n".join(lines), reply_markup=kb)
        return {"ok": True, "source": "telegram", "type": "memory_conflicts", "open_count": digest.open_count, "conflicts": [c.model_dump(mode="json") for c in digest.conflicts], "reply_markup": kb}

    if sub == "forget":
        if user_role.strip().lower() not in {"developer", "admin"}:
            if send_fn:
                await send_fn(chat_id, "⛔ מחיקת עובדת זיכרון מחייבת הרשאת developer או admin.")
            return {"ok": False, "source": "telegram", "type": "memory_forget", "status_code": 403, "error": "forbidden"}
        fact_id = _validate_fact_id(rest)
        if not fact_id:
            if send_fn:
                await send_fn(chat_id, "⚠️ שימוש: `/memory forget <fact_id>`")
            return {"ok": False, "source": "telegram", "type": "memory_forget", "error": "invalid_fact_id"}
        action_id, mode = await _enqueue_forget_hitl(fact_id, tenant_id=tenant_id, requested_by=requested_by, hitl_service_url=hitl_service_url)
        kb = {"inline_keyboard": [[{"text": "Approve", "callback_data": f"approve:{action_id}"}, {"text": "Reject", "callback_data": f"reject:{action_id}"}]]}
        if send_fn:
            await send_fn(chat_id, f"🛡️ בקשת מחיקת זיכרון `{fact_id}` הועברה לאישור HITL (MEDIUM, `{action_id}`).", reply_markup=kb)
        return {"ok": True, "source": "telegram", "type": "memory_forget", "mode": mode, "fact_id": fact_id, "action_id": action_id, "requires_hitl": True, "reply_markup": kb}

    if send_fn:
        await send_fn(chat_id, f"⚠️ שימוש:\n{MEMORY_HELP_LINE}")
    return {"ok": False, "source": "telegram", "type": "memory_unknown", "error": "invalid_subcommand"}

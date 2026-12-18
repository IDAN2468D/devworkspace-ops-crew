"""Persistent SQLite-backed MCP tools for Voice WebRTC workspace tasks."""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

import shared.events as shared_events
from services.mcp_server_service.config import get_mcp_server_settings
from shared.events import TOPIC_OPS_RUN_COMPLETED, KafkaEventBus

logger = logging.getLogger(__name__)
VALID_PRIORITIES: frozenset[str] = frozenset({"low", "medium", "high", "critical"})
_EVENT_BUS: KafkaEventBus | None = None

_CREATE_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS voice_tasks ("
    "task_id TEXT PRIMARY KEY, title TEXT, description TEXT, priority TEXT, "
    "project TEXT, source TEXT, telegram_chat_id TEXT, created_at TEXT)"
)
_SELECT_COLS = "task_id, title, description, priority, project, source, telegram_chat_id, created_at"


def _connect_db() -> sqlite3.Connection:
    settings = get_mcp_server_settings()
    db_path = Path(os.getenv("VOICE_TASKS_DB_PATH") or settings.voice_tasks_db_path or "data/voice_tasks.db")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute(_CREATE_TABLE_SQL)
    conn.commit()
    return conn


def _get_event_bus() -> KafkaEventBus:
    global _EVENT_BUS
    getter = getattr(shared_events, "get_event_bus", None)
    if callable(getter):
        return getter()
    if _EVENT_BUS is None:
        settings = get_mcp_server_settings()
        kafka_enabled = os.getenv("KAFKA_ENABLED", str(settings.kafka_enabled)).strip().lower() == "true"
        bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS") or settings.kafka_bootstrap_servers
        _EVENT_BUS = KafkaEventBus(service_name=settings.service_name, bootstrap_servers=bootstrap, enabled=kafka_enabled)
    return _EVENT_BUS


async def _forward_to_apev(task: dict[str, Any]) -> bool:
    settings = get_mcp_server_settings()
    if os.getenv("VOICE_ROUTE_TO_APEV", str(settings.voice_route_to_apev)).strip().lower() != "true":
        return False
    ops_url = (os.getenv("OPS_AGENT_URL") or settings.ops_agent_service_url).rstrip("/")
    body = {
        "prompt": f"Execute workspace task {task['task_id']}: {task['title']} — {task['description']}",
        "source": task["source"],
        "task_id": task["task_id"],
        "project": task["project"],
        "priority": task["priority"],
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(f"{ops_url}/api/v1/ops/apev/run", json=body)
            resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning("Failed forwarding voice task %s to APEV: %s", task["task_id"], exc)
        return False


async def _publish_task_event(task: dict[str, Any]) -> bool:
    bus = _get_event_bus()
    summary = f"[{task['priority'].upper()}] {task['title']} ({task['project']})"
    if task["description"]:
        summary = f"{summary}: {task['description']}"
    payload = {
        "source": task["source"],
        "task_id": task["task_id"],
        "title": task["title"],
        "priority": task["priority"],
        "project": task["project"],
        "description": task["description"],
        "summary": summary,
        "telegram_chat_id": task["telegram_chat_id"],
    }
    try:
        if getattr(bus, "enabled", False) and getattr(bus, "_producer", None) is None:
            await bus.start_producer()
        await bus.publish(TOPIC_OPS_RUN_COMPLETED, event_type=TOPIC_OPS_RUN_COMPLETED, payload=payload, key=task["task_id"])
        return True
    except Exception as exc:
        logger.warning("Failed publishing voice task event %s: %s", task["task_id"], exc)
        return False


async def create_workspace_task(
    args: dict[str, Any] | None = None,
    *,
    title: str | None = None,
    description: str | None = None,
    priority: str | None = None,
    project: str | None = None,
    source: str | None = None,
    telegram_chat_id: str | None = None,
) -> dict[str, Any]:
    """Validate and persist a workspace task to SQLite, optionally forward to APEV, and emit event."""
    data = dict(args) if isinstance(args, dict) else {}
    overrides = {
        "title": title, "description": description, "priority": priority,
        "project": project, "source": source, "telegram_chat_id": telegram_chat_id,
    }
    data.update({k: v for k, v in overrides.items() if v is not None})

    clean_title = str(data.get("title") or "").strip()
    if not clean_title:
        raise ValueError("title is required and cannot be empty")
    raw_priority = str(data.get("priority") or "medium").strip().lower()
    if raw_priority not in VALID_PRIORITIES:
        raise ValueError(f"Invalid priority '{raw_priority}'; expected one of {sorted(VALID_PRIORITIES)}")

    raw_chat = data.get("telegram_chat_id")
    task = {
        "task_id": f"TASK-{uuid4().hex[:6].upper()}",
        "title": clean_title,
        "description": str(data.get("description") or "").strip(),
        "priority": raw_priority,
        "project": str(data.get("project") or "general").strip() or "general",
        "source": str(data.get("source") or "voice_webrtc").strip() or "voice_webrtc",
        "telegram_chat_id": str(raw_chat).strip() if raw_chat is not None and str(raw_chat).strip() else None,
        "created_at": datetime.now(UTC).isoformat(),
    }
    with _connect_db() as conn:
        conn.execute(
            f"INSERT INTO voice_tasks ({_SELECT_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task["task_id"], task["title"], task["description"], task["priority"],
                task["project"], task["source"], task["telegram_chat_id"], task["created_at"],
            ),
        )
        conn.commit()

    apev_routed = await _forward_to_apev(task)
    event_published = await _publish_task_event(task)
    return {**task, "status": "created", "apev_routed": apev_routed, "event_published": event_published}


async def list_recent_tasks(
    args: dict[str, Any] | None = None,
    *,
    limit: int | None = None,
    project: str | None = None,
) -> dict[str, Any]:
    """Query recent persisted workspace tasks ordered by created_at DESC."""
    data = dict(args) if isinstance(args, dict) else {}
    if limit is not None:
        data["limit"] = limit
    if project is not None:
        data["project"] = project

    try:
        resolved_limit = max(1, min(int(data.get("limit", 5)), 50))
    except (TypeError, ValueError) as exc:
        raise ValueError("limit must be an integer") from exc

    clean_project = str(data.get("project") or "").strip()
    with _connect_db() as conn:
        if clean_project:
            rows = conn.execute(
                f"SELECT {_SELECT_COLS} FROM voice_tasks WHERE project = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (clean_project, resolved_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {_SELECT_COLS} FROM voice_tasks ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (resolved_limit,),
            ).fetchall()

    tasks = [dict(row) for row in rows]
    return {"tasks": tasks, "count": len(tasks)}

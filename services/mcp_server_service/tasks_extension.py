"""MCP io.modelcontextprotocol/tasks extension with in-memory task & subscription registry."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

VALID_TASK_STATUSES = frozenset({"queued", "running", "input_required", "completed", "failed", "cancelled"})
TASK_RPC_METHODS = frozenset({"tasks/create", "tasks/get", "tasks/update", "subscriptions/listen"})


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class TaskRegistry:
    """Stateless-friendly in-memory store for MCP Tasks & subscriptions/listen."""

    def __init__(self) -> None:
        self._tasks: dict[str, dict[str, Any]] = {}
        self._subscriptions: dict[str, dict[str, Any]] = {}

    def reset(self) -> None:
        """Clear all stored tasks and subscriptions (for test isolation)."""
        self._tasks.clear()
        self._subscriptions.clear()

    def create_task(
        self,
        name: str,
        payload: dict[str, Any] | None = None,
        *,
        tenant_id: str = "default",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        task_name = (name or "").strip()
        if not task_name:
            raise ValueError("Task 'name' is required")
        now = _utc_now()
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        record: dict[str, Any] = {
            "taskId": task_id,
            "name": task_name,
            "status": "queued",
            "progress": 0,
            "tenantId": tenant_id,
            "payload": dict(payload or {}),
            "metadata": dict(metadata or {}),
            "result": None,
            "error": None,
            "createdAt": now,
            "updatedAt": now,
            "events": [{"type": "task.created", "status": "queued", "timestamp": now}],
        }
        self._tasks[task_id] = record
        self._notify(tenant_id, task_id, "task.created", {"taskId": task_id, "status": "queued", "timestamp": now})
        return self._public_task(record)

    def get_task(self, task_id: str, *, tenant_id: str | None = None) -> dict[str, Any]:
        record = self._tasks.get((task_id or "").strip())
        if not record or (tenant_id and record["tenantId"] != tenant_id):
            raise LookupError(f"Task '{task_id}' not found")
        return self._public_task(record)

    def update_task(
        self,
        task_id: str,
        *,
        status: str | None = None,
        progress: int | None = None,
        result: Any = None,
        error: str | None = None,
        note: str | None = None,
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        record = self._tasks.get((task_id or "").strip())
        if not record or (tenant_id and record["tenantId"] != tenant_id):
            raise LookupError(f"Task '{task_id}' not found")
        if status is not None:
            normalized = status.strip().lower()
            if normalized not in VALID_TASK_STATUSES:
                raise ValueError(f"Invalid task status '{status}'. Allowed: {sorted(VALID_TASK_STATUSES)}")
            record["status"] = normalized
        if progress is not None:
            if not isinstance(progress, int) or not (0 <= progress <= 100):
                raise ValueError("Task 'progress' must be an integer between 0 and 100")
            record["progress"] = progress
        if result is not None:
            record["result"] = result
        if error is not None:
            record["error"] = error
        now = _utc_now()
        record["updatedAt"] = now
        event: dict[str, Any] = {
            "type": "task.updated",
            "taskId": record["taskId"],
            "status": record["status"],
            "progress": record["progress"],
            "timestamp": now,
        }
        if note:
            event["note"] = note
        record["events"].append(event)
        self._notify(record["tenantId"], record["taskId"], "task.updated", event)
        return self._public_task(record)

    def listen(
        self,
        *,
        task_id: str | None = None,
        events: list[str] | None = None,
        callback_uri: str | None = None,
        tenant_id: str = "default",
    ) -> dict[str, Any]:
        target_task = (task_id or "*").strip() or "*"
        if target_task != "*":
            self.get_task(target_task, tenant_id=tenant_id)
        sub_id = f"sub_{uuid.uuid4().hex[:12]}"
        sub: dict[str, Any] = {
            "subscriptionId": sub_id,
            "taskId": target_task,
            "events": list(events or ["task.created", "task.updated"]),
            "callbackUri": callback_uri,
            "tenantId": tenant_id,
            "createdAt": _utc_now(),
            "deliveredEvents": [],
        }
        self._subscriptions[sub_id] = sub
        return dict(sub)

    def get_subscription(self, subscription_id: str) -> dict[str, Any]:
        sub = self._subscriptions.get((subscription_id or "").strip())
        if not sub:
            raise LookupError(f"Subscription '{subscription_id}' not found")
        return dict(sub)

    def _notify(self, tenant_id: str, task_id: str, event_type: str, event: dict[str, Any]) -> None:
        for sub in self._subscriptions.values():
            if sub["tenantId"] != tenant_id:
                continue
            if sub["taskId"] not in ("*", task_id):
                continue
            if event_type in sub["events"]:
                sub["deliveredEvents"].append(dict(event))

    @staticmethod
    def _public_task(record: dict[str, Any]) -> dict[str, Any]:
        return {**record, "events": list(record["events"])}


TASK_REGISTRY = TaskRegistry()


def handle_tasks_rpc(method: str, params: dict[str, Any], *, tenant_id: str = "default") -> dict[str, Any]:
    """Dispatch io.modelcontextprotocol/tasks JSON-RPC methods."""
    if method == "tasks/create":
        return {
            "task": TASK_REGISTRY.create_task(
                name=str(params.get("name") or ""),
                payload=params.get("payload") or params.get("arguments"),
                tenant_id=tenant_id,
                metadata=params.get("metadata"),
            )
        }
    if method == "tasks/get":
        task_id = str(params.get("taskId") or params.get("task_id") or "")
        return {"task": TASK_REGISTRY.get_task(task_id, tenant_id=tenant_id)}
    if method == "tasks/update":
        task_id = str(params.get("taskId") or params.get("task_id") or "")
        return {
            "task": TASK_REGISTRY.update_task(
                task_id,
                status=params.get("status"),
                progress=params.get("progress"),
                result=params.get("result"),
                error=params.get("error"),
                note=params.get("note"),
                tenant_id=tenant_id,
            )
        }
    if method == "subscriptions/listen":
        return {
            "subscription": TASK_REGISTRY.listen(
                task_id=params.get("taskId") or params.get("task_id"),
                events=params.get("events"),
                callback_uri=params.get("callbackUri") or params.get("callback_uri"),
                tenant_id=tenant_id,
            )
        }
    raise ValueError(f"Unsupported tasks extension method '{method}'")

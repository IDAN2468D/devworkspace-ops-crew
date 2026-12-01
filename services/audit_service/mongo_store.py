from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from shared.schemas import AgentRunTrace, AuditAnalyticsSummary, AuditEventRecord


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _is_edited(event_type: str, payload: dict[str, Any]) -> bool:
    return event_type == "hitl.action.edited" or bool(
        payload.get("edited") or payload.get("was_edited") or str(payload.get("edited_via") or "").strip()
    )


def _ts_filter(from_ts: datetime | None, to_ts: datetime | None) -> dict[str, datetime]:
    return {**({"$gte": _as_utc(from_ts)} if from_ts else {}), **({"$lte": _as_utc(to_ts)} if to_ts else {})}


def _build_summary(
    tenant_id: str, total_events: int, total_runs: int, cost_per_agent: dict[str, float],
    runs_per_agent: dict[str, int], decided: int, approved: int, rejected: int,
    edited: int, guardrails: int, errors: int, total_latency: float,
) -> AuditAnalyticsSummary:
    denom = decided or edited
    return AuditAnalyticsSummary(
        tenant_id=tenant_id, total_events=total_events, total_runs=total_runs,
        total_cost_usd=round(sum(cost_per_agent.values()), 6), cost_per_agent=cost_per_agent,
        runs_per_agent=runs_per_agent, hitl_total_decisions=decided,
        hitl_approval_rate=round(approved / denom, 4) if denom else 0.0,
        hitl_rejection_rate=round(rejected / denom, 4) if denom else 0.0,
        hitl_edit_rate=round(min(edited, denom) / denom, 4) if denom else 0.0,
        guardrail_block_count=guardrails, error_count=errors,
        avg_latency_ms=round(total_latency / total_runs, 2) if total_runs else 0.0,
    )


class InMemoryAuditStore:
    """In-memory audit store mirroring AuditMongoStore for fast tests and fallback."""

    backend: str = "in_memory"

    def __init__(self) -> None:
        self.connected: bool = True
        self.events: list[AuditEventRecord] = []
        self.agent_runs: dict[str, AgentRunTrace] = {}

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.connected = False

    def clear(self) -> None:
        self.events.clear()
        self.agent_runs.clear()

    async def insert_event(self, record: AuditEventRecord) -> AuditEventRecord:
        self.events.append(record)
        return record

    async def upsert_agent_run(self, run: AgentRunTrace) -> AgentRunTrace:
        self.agent_runs[run.run_id] = run
        return run

    async def query_events(self, tenant_id: str, *, event_type: str | None = None, from_ts: datetime | None = None, to_ts: datetime | None = None, limit: int = 50) -> list[AuditEventRecord]:
        items = [e for e in self.events if e.tenant_id == tenant_id and (not event_type or e.event_type == event_type) and (from_ts is None or _as_utc(e.timestamp) >= _as_utc(from_ts)) and (to_ts is None or _as_utc(e.timestamp) <= _as_utc(to_ts))]
        items.sort(key=lambda e: _as_utc(e.timestamp), reverse=True)
        return items[:limit]

    async def query_runs(self, tenant_id: str, *, agent_name: str | None = None, status: str | None = None, from_ts: datetime | None = None, to_ts: datetime | None = None, limit: int = 50) -> list[AgentRunTrace]:
        items = [r for r in self.agent_runs.values() if r.tenant_id == tenant_id and (not agent_name or r.agent_name == agent_name) and (not status or r.status == status) and (from_ts is None or _as_utc(r.created_at) >= _as_utc(from_ts)) and (to_ts is None or _as_utc(r.created_at) <= _as_utc(to_ts))]
        items.sort(key=lambda r: _as_utc(r.created_at), reverse=True)
        return items[:limit]

    async def get_trace_timeline(self, tenant_id: str, trace_id: str) -> tuple[list[AuditEventRecord], list[AgentRunTrace]]:
        ev = sorted((e for e in self.events if e.tenant_id == tenant_id and e.trace_id == trace_id), key=lambda e: _as_utc(e.timestamp))
        rn = sorted((r for r in self.agent_runs.values() if r.tenant_id == tenant_id and r.trace_id == trace_id), key=lambda r: _as_utc(r.created_at))
        return ev, rn

    async def get_agent_run(self, tenant_id: str, run_id: str) -> AgentRunTrace | None:
        run = self.agent_runs.get(run_id)
        return run if run is not None and run.tenant_id == tenant_id else None

    async def get_analytics_summary(self, tenant_id: str) -> AuditAnalyticsSummary:
        t_events = [e for e in self.events if e.tenant_id == tenant_id]
        t_runs = [r for r in self.agent_runs.values() if r.tenant_id == tenant_id]
        cost_map: dict[str, float] = defaultdict(float)
        runs_map: dict[str, int] = defaultdict(int)
        for run in t_runs:
            cost_map[run.agent_name] += run.cost_usd
            runs_map[run.agent_name] += 1
        cost_sorted = {k: round(v, 6) for k, v in sorted(cost_map.items(), key=lambda kv: kv[1], reverse=True)}
        decided = [e for e in t_events if e.event_type == "hitl.action.decided"]
        approved = sum(1 for e in decided if str(e.payload.get("status", "")).lower() in ("approved", "executed"))
        rejected = sum(1 for e in decided if str(e.payload.get("status", "")).lower() == "rejected")
        edited = sum(1 for e in t_events if _is_edited(e.event_type, e.payload))
        guardrails = sum(1 for r in t_runs if r.guardrail_blocked) + sum(1 for e in t_events if e.event_type == "guardrail.blocked")
        errors = sum(1 for r in t_runs if r.status in ("failed", "error"))
        return _build_summary(
            tenant_id, len(t_events), len(t_runs), cost_sorted, dict(runs_map),
            len(decided), approved, rejected, edited, guardrails, errors, sum(r.latency_ms for r in t_runs),
        )


class AuditMongoStore:
    """Async MongoDB 7 audit store powered by Motor with Aggregation Pipelines."""

    backend: str = "mongodb"

    def __init__(self, mongo_uri: str, db_name: str) -> None:
        self._uri, self._db_name = mongo_uri, db_name
        self._client: Any = None
        self._events: Any = None
        self._runs: Any = None
        self.connected: bool = False

    async def connect(self) -> None:
        from motor.motor_asyncio import AsyncIOMotorClient

        kwargs: dict[str, Any] = {"serverSelectionTimeoutMS": 5000}
        if self._uri.startswith("mongodb+srv://"):
            try:
                import certifi

                kwargs["tlsCAFile"] = certifi.where()
            except ImportError:
                pass
        self._client = AsyncIOMotorClient(self._uri, **kwargs)
        db = self._client[self._db_name]
        self._events, self._runs = db["domain_events"], db["agent_runs"]
        for spec, kw in (([("tenant_id", 1), ("timestamp", -1)], {}), ([("trace_id", 1)], {}), ([("tenant_id", 1), ("event_type", 1)], {})):
            await self._events.create_index(spec, **kw)
        for spec, kw in (([("run_id", 1)], {"unique": True}), ([("tenant_id", 1), ("created_at", -1)], {}), ([("agent_name", 1)], {})):
            await self._runs.create_index(spec, **kw)
        self.connected = True

    async def close(self) -> None:
        if self._client is not None:
            self._client.close()
        self.connected = False

    async def insert_event(self, record: AuditEventRecord) -> AuditEventRecord:
        await self._events.insert_one(record.model_dump(mode="python"))
        return record

    async def upsert_agent_run(self, run: AgentRunTrace) -> AgentRunTrace:
        await self._runs.replace_one({"run_id": run.run_id}, run.model_dump(mode="python"), upsert=True)
        return run

    async def query_events(self, tenant_id: str, *, event_type: str | None = None, from_ts: datetime | None = None, to_ts: datetime | None = None, limit: int = 50) -> list[AuditEventRecord]:
        filt: dict[str, Any] = {"tenant_id": tenant_id, **({"event_type": event_type} if event_type else {})}
        if ts := _ts_filter(from_ts, to_ts):
            filt["timestamp"] = ts
        docs = await self._events.find(filt, {"_id": 0}).sort("timestamp", -1).to_list(length=limit)
        return [AuditEventRecord.model_validate(d) for d in docs]

    async def query_runs(self, tenant_id: str, *, agent_name: str | None = None, status: str | None = None, from_ts: datetime | None = None, to_ts: datetime | None = None, limit: int = 50) -> list[AgentRunTrace]:
        filt: dict[str, Any] = {"tenant_id": tenant_id, **({"agent_name": agent_name} if agent_name else {}), **({"status": status} if status else {})}
        if ts := _ts_filter(from_ts, to_ts):
            filt["created_at"] = ts
        docs = await self._runs.find(filt, {"_id": 0}).sort("created_at", -1).to_list(length=limit)
        return [AgentRunTrace.model_validate(d) for d in docs]

    async def get_trace_timeline(self, tenant_id: str, trace_id: str) -> tuple[list[AuditEventRecord], list[AgentRunTrace]]:
        q = {"tenant_id": tenant_id, "trace_id": trace_id}
        ev_docs = await self._events.find(q, {"_id": 0}).sort("timestamp", 1).to_list(length=500)
        run_docs = await self._runs.find(q, {"_id": 0}).sort("created_at", 1).to_list(length=200)
        return [AuditEventRecord.model_validate(d) for d in ev_docs], [AgentRunTrace.model_validate(d) for d in run_docs]

    async def get_agent_run(self, tenant_id: str, run_id: str) -> AgentRunTrace | None:
        doc = await self._runs.find_one({"tenant_id": tenant_id, "run_id": run_id}, {"_id": 0})
        return AgentRunTrace.model_validate(doc) if doc else None

    async def get_analytics_summary(self, tenant_id: str) -> AuditAnalyticsSummary:
        run_pipe = [
            {"$match": {"tenant_id": tenant_id}},
            {"$group": {"_id": "$agent_name", "runs": {"$sum": 1}, "cost": {"$sum": "$cost_usd"}, "lat": {"$sum": "$latency_ms"}, "gb": {"$sum": {"$cond": ["$guardrail_blocked", 1, 0]}}, "err": {"$sum": {"$cond": [{"$in": ["$status", ["failed", "error"]]}, 1, 0]}}}},
            {"$sort": {"cost": -1}},
        ]
        ev_pipe = [
            {"$match": {"tenant_id": tenant_id}},
            {"$group": {"_id": None, "total": {"$sum": 1}, "gb": {"$sum": {"$cond": [{"$eq": ["$event_type", "guardrail.blocked"]}, 1, 0]}}, "dec": {"$sum": {"$cond": [{"$eq": ["$event_type", "hitl.action.decided"]}, 1, 0]}}, "app": {"$sum": {"$cond": [{"$and": [{"$eq": ["$event_type", "hitl.action.decided"]}, {"$in": ["$payload.status", ["approved", "executed"]]}]}, 1, 0]}}, "rej": {"$sum": {"$cond": [{"$and": [{"$eq": ["$event_type", "hitl.action.decided"]}, {"$eq": ["$payload.status", "rejected"]}]}, 1, 0]}}, "ed": {"$sum": {"$cond": [{"$or": [{"$eq": ["$event_type", "hitl.action.edited"]}, {"$eq": ["$payload.edited", True]}, {"$eq": ["$payload.was_edited", True]}, {"$gt": [{"$strLenCP": {"$ifNull": ["$payload.edited_via", ""]}}, 0]}]}, 1, 0]}}}},
        ]
        r_rows = await self._runs.aggregate(run_pipe).to_list(length=100)
        e_rows = await self._events.aggregate(ev_pipe).to_list(length=1)
        ev = e_rows[0] if e_rows else {"total": 0, "gb": 0, "dec": 0, "app": 0, "rej": 0, "ed": 0}
        return _build_summary(
            tenant_id, int(ev["total"]), sum(int(r["runs"]) for r in r_rows),
            {str(r["_id"]): round(float(r["cost"]), 6) for r in r_rows}, {str(r["_id"]): int(r["runs"]) for r in r_rows},
            int(ev["dec"]), int(ev["app"]), int(ev["rej"]), int(ev["ed"]),
            sum(int(r["gb"]) for r in r_rows) + int(ev["gb"]), sum(int(r["err"]) for r in r_rows), sum(float(r["lat"]) for r in r_rows),
        )

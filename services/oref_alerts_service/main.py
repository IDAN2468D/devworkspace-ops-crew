"""FastAPI HTTP server for oref-alerts-service (:8017, Phase 44 + Phase 45)."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Header, Query
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from services.oref_alerts_service.client import OrefClient, build_alert_from_payload
from services.oref_alerts_service.config import get_oref_settings
from services.oref_alerts_service.debounce import MultiWaveDebouncer
from services.oref_alerts_service.poller import OrefAlertPoller
from services.oref_alerts_service.v3_router import create_v3_router
from shared import schemas_phase45_oref as s45
from shared.schemas_phase44_oref import SAFETY_DISCLAIMER, OrefAlertError, OrefSubscriptionRequest

_WRITE_ROLES: frozenset[str] = frozenset({"operator", "developer", "admin"})


class _ProfileBody(BaseModel):
    profile_id: str | None = Field(default=None, max_length=64); tenant_id: str | None = Field(default=None, max_length=64)  # noqa: E702
    chat_id: str = Field(..., min_length=1, max_length=64); name: str = Field(..., min_length=1, max_length=64)  # noqa: E702
    cities: list[str] = Field(default_factory=lambda: ["*"]); quiet_hours: s45.QuietHoursConfig = Field(default_factory=s45.QuietHoursConfig)  # noqa: E702
    quiet_override_categories: list[s45.ThreatCategory] = Field(default_factory=lambda: ["rockets", "uav_aircraft", "earthquake", "terrorist_infiltration"])
    priority: str = "critical"; enabled: bool = True  # noqa: E702


class _DrillBody(BaseModel):
    city: str = Field(..., min_length=1, max_length=128); chat_id: str = Field(default="default", max_length=64); waves: int = Field(default=2, ge=1, le=3)  # noqa: E702


def _err(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"ok": False, "error_code": code, "message": message, "safety_disclaimer": SAFETY_DISCLAIMER})


def _tenant(hdr: str | None, fallback: str | None = None) -> str:
    return (hdr or fallback or "default").strip() or "default"


def create_app(poller: OrefAlertPoller | None = None) -> FastAPI:
    settings = get_oref_settings()
    if poller is None:
        client = OrefClient(
            alerts_url=settings.oref_alerts_url, history_url=settings.oref_history_url,
            live_enabled=settings.oref_live_enabled, offline_fallback=settings.oref_offline_fallback,
            timeout_seconds=settings.oref_http_timeout_seconds,
        )
        poller = OrefAlertPoller(
            client, poll_interval_seconds=settings.oref_poll_interval_seconds, target_cities=settings.oref_target_cities,
            notify_enabled=settings.oref_notify_enabled, voice_alerts_enabled=settings.oref_voice_alerts_enabled,
            notification_service_url=settings.notification_service_url, state_db_path=settings.oref_state_db_path,
            history_limit=settings.oref_history_limit, database_url=settings.oref_database_url,
            debounce_seconds=settings.oref_debounce_seconds, degraded_alert_seconds=settings.oref_degraded_alert_seconds,
            degraded_cooldown_seconds=settings.oref_degraded_cooldown_seconds, kafka_enabled=settings.kafka_enabled,
            kafka_bootstrap_servers=settings.kafka_bootstrap_servers, direct_notify_fallback=settings.oref_direct_notify_fallback,
            db_query_timeout_seconds=settings.oref_db_query_timeout_seconds,
        )
    drill_hits: dict[str, deque[float]] = defaultdict(deque)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await poller.kafka_publisher.start()
        if settings.oref_auto_poll: poller.start()  # noqa: E701
        try: yield  # noqa: E701
        finally: await poller.stop(); await poller.kafka_publisher.stop()  # noqa: E701, E702

    app = FastAPI(title="Pikud HaOref Alerts Service", version="2.0.0", lifespan=lifespan)
    app.state.poller = poller

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {**app.state.poller.status().model_dump(mode="json"), "delivery_mode": app.state.poller.kafka_publisher.delivery_mode}

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics() -> PlainTextResponse:
        return PlainTextResponse(content=app.state.poller.metrics.render_prometheus(), media_type="text/plain; version=0.0.4; charset=utf-8")

    @app.get("/api/v1/oref/status")
    def get_status() -> dict[str, Any]:
        return {**app.state.poller.status().model_dump(mode="json"), "delivery_mode": app.state.poller.kafka_publisher.delivery_mode}

    @app.get("/api/v1/oref/active")
    async def get_active(city: str | None = Query(default=None, max_length=128)) -> dict[str, Any]:
        alerts = app.state.poller.get_active(city=city)
        status = app.state.poller.status()
        return {"mode": status.mode, "poller_state": status.poller_state, "active": len(alerts) > 0, "count": len(alerts), "alerts": [a.model_dump(mode="json") for a in alerts], "safety_disclaimer": SAFETY_DISCLAIMER}

    @app.get("/api/v1/oref/history")
    async def get_history(city: str | None = Query(default=None, max_length=128), limit: int = Query(default=20, ge=1, le=100), cached_only: bool = Query(default=False)) -> dict[str, Any]:
        alerts = app.state.poller.get_history(city=city, limit=limit)
        mode = app.state.poller.status().mode
        if not cached_only and (not alerts or app.state.poller.client.live_enabled):
            try:
                fetched, fetched_mode = await app.state.poller.client.fetch_history_alerts(limit=limit, city=city)
                if not alerts:
                    alerts, mode = fetched, fetched_mode
                elif fetched_mode == "live" and fetched:
                    seen = {a.id for a in alerts} | {(a.title, a.alert_date[:16], a.cat) for a in alerts}
                    alerts = (alerts + [f for f in fetched if f.id not in seen and (f.title, f.alert_date[:16], f.cat) not in seen])[:limit]
            except OrefAlertError as exc:
                if not alerts:
                    return _err(exc.status_code, exc.code, str(exc))
            if city and city.strip() != "*":
                needle = city.strip()
                alerts = [a for a in alerts if any(needle in c or c in needle for c in a.cities)]
            alerts = alerts[:limit]
        return {"mode": mode, "count": len(alerts), "alerts": [a.model_dump(mode="json") for a in alerts], "safety_disclaimer": SAFETY_DISCLAIMER}

    @app.get("/api/v1/oref/subscriptions")
    def list_subscriptions() -> dict[str, Any]:
        return {"subscriptions": app.state.poller.list_subscriptions(), "safety_disclaimer": SAFETY_DISCLAIMER}

    @app.post("/api/v1/oref/subscriptions")
    def add_subscription(req: OrefSubscriptionRequest) -> dict[str, Any]:
        return {"subscriptions": app.state.poller.add_subscription(req.city), "safety_disclaimer": SAFETY_DISCLAIMER}

    @app.delete("/api/v1/oref/subscriptions/{city}")
    def remove_subscription(city: str) -> dict[str, Any]:
        return {"subscriptions": app.state.poller.remove_subscription(city), "safety_disclaimer": SAFETY_DISCLAIMER}

    @app.get("/api/v1/oref/stats")
    def get_stats(days: int = Query(default=7, ge=1, le=90), include_drills: bool = Query(default=False)) -> Any:
        try:
            app.state.poller.metrics.record_db_query(app.state.poller.storage.backend, "ro")
            return app.state.poller.storage.query_stats(window_days=days, include_drills=include_drills, timeout_seconds=app.state.poller.db_query_timeout_seconds).model_dump(mode="json")
        except OrefAlertError as exc:
            if exc.code == s45.OREF_DB_READONLY_VIOLATION:
                app.state.poller.metrics.db_guard_blocks_total += 1
            return _err(exc.status_code, exc.code, str(exc))

    @app.get("/api/v1/oref/profiles")
    def list_profiles(chat_id: str | None = Query(default=None), x_tenant_id: str | None = Header(default=None)) -> dict[str, Any]:
        items = app.state.poller.storage.list_profiles(_tenant(x_tenant_id), chat_id=chat_id)
        return {"ok": True, "profiles": [p.model_dump(mode="json") for p in items], "safety_disclaimer": SAFETY_DISCLAIMER}

    @app.post("/api/v1/oref/profiles", status_code=201)
    def create_profile(body: _ProfileBody, x_tenant_id: str | None = Header(default=None), x_user_role: str | None = Header(default="admin")) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, s45.FORBIDDEN, "Creating profiles requires operator, developer, or admin role.")
        prof = s45.SubscriptionProfile(profile_id=body.profile_id or f"prof_{uuid4().hex[:8]}", tenant_id=_tenant(x_tenant_id, body.tenant_id), chat_id=body.chat_id, name=body.name, cities=body.cities, quiet_hours=body.quiet_hours, quiet_override_categories=body.quiet_override_categories, priority=body.priority, enabled=body.enabled)  # type: ignore[arg-type]
        return app.state.poller.storage.upsert_profile(prof).model_dump(mode="json")

    @app.get("/api/v1/oref/profiles/{profile_id}")
    def get_profile(profile_id: str, x_tenant_id: str | None = Header(default=None)) -> Any:
        found = app.state.poller.storage.get_profile(_tenant(x_tenant_id), profile_id)
        return found.model_dump(mode="json") if found else _err(404, s45.OREF_PROFILE_NOT_FOUND, f"Profile '{profile_id}' not found.")

    @app.put("/api/v1/oref/profiles/{profile_id}")
    def update_profile(profile_id: str, body: _ProfileBody, x_tenant_id: str | None = Header(default=None), x_user_role: str | None = Header(default="admin")) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, s45.FORBIDDEN, "Updating profiles requires operator, developer, or admin role.")
        tid = _tenant(x_tenant_id, body.tenant_id)
        if not app.state.poller.storage.get_profile(tid, profile_id):
            return _err(404, s45.OREF_PROFILE_NOT_FOUND, f"Profile '{profile_id}' not found.")
        prof = s45.SubscriptionProfile(profile_id=profile_id, tenant_id=tid, chat_id=body.chat_id, name=body.name, cities=body.cities, quiet_hours=body.quiet_hours, quiet_override_categories=body.quiet_override_categories, priority=body.priority, enabled=body.enabled)  # type: ignore[arg-type]
        return app.state.poller.storage.upsert_profile(prof).model_dump(mode="json")

    @app.delete("/api/v1/oref/profiles/{profile_id}")
    def delete_profile(profile_id: str, x_tenant_id: str | None = Header(default=None), x_user_role: str | None = Header(default="admin")) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, s45.FORBIDDEN, "Deleting profiles requires operator, developer, or admin role.")
        if not app.state.poller.storage.delete_profile(_tenant(x_tenant_id), profile_id):
            return _err(404, s45.OREF_PROFILE_NOT_FOUND, f"Profile '{profile_id}' not found.")
        return {"ok": True, "deleted": profile_id, "safety_disclaimer": SAFETY_DISCLAIMER}

    @app.post("/api/v1/oref/drill")
    async def run_drill(body: _DrillBody, x_user_role: str | None = Header(default="admin")) -> Any:
        if (x_user_role or "viewer").strip().lower() not in _WRITE_ROLES:
            return _err(403, s45.FORBIDDEN, "Drill requires operator, developer, or admin role.")
        now_m, bucket = time.monotonic(), drill_hits[body.chat_id]
        while bucket and now_m - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= 3:
            return _err(429, s45.OREF_DRILL_RATE_LIMITED, "Max 3 drills per 60s per chat_id.")
        bucket.append(now_m)
        t0 = time.perf_counter()
        drill_debouncer = MultiWaveDebouncer(window_seconds=app.state.poller.debouncer.window_seconds)
        for idx in range(body.waves):
            wave = build_alert_from_payload({"id": f"drill-{uuid4().hex[:6]}-{idx}", "cat": "1", "title": "[תרגיל] ירי רקטות וטילים", "desc": "תרגיל בלבד", "data": [body.city]}, source="drill", is_drill=True)
            app.state.poller.storage.record_alert(wave); drill_debouncer.add(wave)  # noqa: E702
        t1 = time.perf_counter()
        for batch in drill_debouncer.flush_all(): await app.state.poller.kafka_publisher.publish_triggered(batch)  # noqa: E701
        clear_a = build_alert_from_payload({"id": f"drill-clr-{uuid4().hex[:6]}", "cat": "10", "title": "[תרגיל] סיום אירוע", "desc": "סיום תרגיל", "data": [body.city]}, source="drill", is_drill=True)
        await app.state.poller.kafka_publisher.publish_cleared(clear_a)
        t2 = time.perf_counter()
        return s45.OrefDrillReport(city=body.city, waves_sent=body.waves, all_clear_sent=True, latency_ms={"poll_to_emit_ms": round((t1 - t0) * 1000, 2), "emit_to_notify_ms": round((t2 - t1) * 1000, 2), "total_e2e_ms": round((t2 - t0) * 1000, 2)}).model_dump(mode="json")

    app.include_router(create_v3_router(app.state.poller))
    return app


app = create_app()

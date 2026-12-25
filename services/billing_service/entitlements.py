"""Tenant-isolated SQLite entitlements and quota enforcement (Phase 35C)."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from shared.schemas_phase35_billing import (
    PLAN_QUOTAS,
    BillingStatus,
    PlanOverrideDraftRequest,
    PlanTier,
    QuotaCheckRequest,
    QuotaCheckResponse,
    TenantEntitlement,
)

logger = logging.getLogger(__name__)
DEFAULT_BILLING_DB_PATH = "data/billing_entitlements.db"
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tenant_entitlements (
    tenant_id TEXT PRIMARY KEY, plan_tier TEXT NOT NULL DEFAULT 'free',
    mcp_call_limit INTEGER NOT NULL, token_limit INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_meter_records (
    record_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, period TEXT NOT NULL,
    mcp_calls INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_tenant_period ON usage_meter_records(tenant_id, period);
"""


def _norm_tenant(tenant_id: str | None) -> str:
    return (tenant_id or "default").strip() or "default"


def _current_period() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def _plan_limits(tier: PlanTier) -> tuple[int, int]:
    q = PLAN_QUOTAS.get(tier, PLAN_QUOTAS["free"])
    return (int(q["mcp_call_limit"]), int(q["token_limit"]))


class EntitlementStore:
    """Thread-safe SQLite store managing plan tiers, usage metering, and 429 quota caps."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        limits_resolver: Callable[[str], tuple[int, int]] | None = None,
    ) -> None:
        self._explicit_path = str(db_path) if db_path is not None else None
        self._limits_resolver = limits_resolver or _plan_limits
        self._lock = threading.Lock()
        self._mem_conn: sqlite3.Connection | None = None
        if self._explicit_path == ":memory:":
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(_SCHEMA_SQL)
            conn.commit()
            self._mem_conn = conn

    def db_path(self) -> str:
        """Resolve active SQLite database path."""
        return self._explicit_path or os.getenv("BILLING_DB_PATH") or DEFAULT_BILLING_DB_PATH

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._mem_conn is not None:
            yield self._mem_conn
            return
        raw = self.db_path()
        Path(raw).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(raw, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA_SQL)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _ensure_row(self, conn: sqlite3.Connection, tenant: str) -> sqlite3.Row:
        sql = (
            "SELECT tenant_id, plan_tier, mcp_call_limit, token_limit, status, updated_at "
            "FROM tenant_entitlements WHERE tenant_id = ?"
        )
        row = conn.execute(sql, (tenant,)).fetchone()
        if row is not None:
            return row
        mcp_lim, tok_lim = self._limits_resolver("free")
        conn.execute(
            "INSERT INTO tenant_entitlements "
            "(tenant_id, plan_tier, mcp_call_limit, token_limit, status, updated_at) "
            "VALUES (?, 'free', ?, ?, 'active', ?)",
            (tenant, mcp_lim, tok_lim, datetime.now(UTC).isoformat()),
        )
        return conn.execute(sql, (tenant,)).fetchone()

    def _sum_usage(self, conn: sqlite3.Connection, tenant: str, period: str) -> tuple[int, int]:
        row = conn.execute(
            "SELECT COALESCE(SUM(mcp_calls), 0) AS calls, COALESCE(SUM(tokens), 0) AS toks "
            "FROM usage_meter_records WHERE tenant_id = ? AND period = ?",
            (tenant, period),
        ).fetchone()
        return (int(row["calls"]), int(row["toks"]))

    def get_status(self, tenant_id: str = "default", period: str | None = None) -> TenantEntitlement:
        """Return entitlement record and current-period usage for tenant_id."""
        tenant, per = _norm_tenant(tenant_id), (period or _current_period()).strip()
        with self._lock, self._connect() as conn:
            row = self._ensure_row(conn, tenant)
            calls, toks = self._sum_usage(conn, tenant, per)
            conn.commit()
        return TenantEntitlement(
            tenant_id=row["tenant_id"], plan_tier=row["plan_tier"],
            mcp_call_limit=int(row["mcp_call_limit"]), token_limit=int(row["token_limit"]),
            mcp_calls_used=calls, tokens_used=toks, period=per,
            status=row["status"], updated_at=row["updated_at"],
        )

    def get_usage(self, tenant_id: str = "default", period: str | None = None) -> dict[str, Any]:
        """Return utilization percentages and remaining quota for tenant_id."""
        ent = self.get_status(tenant_id=tenant_id, period=period)
        return {
            "ok": True, "tenant_id": ent.tenant_id, "period": ent.period, "plan_tier": ent.plan_tier,
            "mcp_calls_used": ent.mcp_calls_used, "mcp_call_limit": ent.mcp_call_limit,
            "mcp_utilization_pct": round((ent.mcp_calls_used / max(ent.mcp_call_limit, 1)) * 100.0, 2),
            "tokens_used": ent.tokens_used, "token_limit": ent.token_limit,
            "token_utilization_pct": round((ent.tokens_used / max(ent.token_limit, 1)) * 100.0, 2),
            "remaining_calls": max(ent.mcp_call_limit - ent.mcp_calls_used, 0),
        }

    def check_and_consume_quota(self, req: QuotaCheckRequest) -> QuotaCheckResponse:
        """Atomically enforce monthly MCP/token caps, returning status_code=429 if exceeded."""
        tenant, per = _norm_tenant(req.tenant_id), _current_period()
        with self._lock, self._connect() as conn:
            row = self._ensure_row(conn, tenant)
            calls_used, toks_used = self._sum_usage(conn, tenant, per)
            mcp_lim, tok_lim, tier = int(row["mcp_call_limit"]), int(row["token_limit"]), row["plan_tier"]
            if calls_used + req.mcp_calls > mcp_lim or toks_used + req.tokens > tok_lim:
                conn.commit()
                return QuotaCheckResponse(
                    tenant_id=tenant, plan_tier=tier, allowed=False, status_code=429,
                    error_code="QUOTA_EXCEEDED", mcp_calls_used=calls_used, mcp_call_limit=mcp_lim,
                    tokens_used=toks_used, token_limit=tok_lim, remaining_calls=max(mcp_lim - calls_used, 0),
                )
            conn.execute(
                "INSERT INTO usage_meter_records (record_id, tenant_id, period, mcp_calls, tokens, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (f"use-{uuid4().hex[:12]}", tenant, per, req.mcp_calls, req.tokens, datetime.now(UTC).isoformat()),
            )
            conn.commit()
            new_calls, new_toks = calls_used + req.mcp_calls, toks_used + req.tokens
        return QuotaCheckResponse(
            tenant_id=tenant, plan_tier=tier, allowed=True, status_code=200, error_code=None,
            mcp_calls_used=new_calls, mcp_call_limit=mcp_lim, tokens_used=new_toks,
            token_limit=tok_lim, remaining_calls=max(mcp_lim - new_calls, 0),
        )

    def set_plan_tier(
        self, tenant_id: str, plan_tier: PlanTier, status: BillingStatus = "active",
    ) -> TenantEntitlement:
        """Persist updated plan tier and corresponding quotas for tenant_id."""
        tenant, (mcp_lim, tok_lim) = _norm_tenant(tenant_id), self._limits_resolver(plan_tier)
        with self._lock, self._connect() as conn:
            self._ensure_row(conn, tenant)
            conn.execute(
                "UPDATE tenant_entitlements SET plan_tier=?, mcp_call_limit=?, token_limit=?, "
                "status=?, updated_at=? WHERE tenant_id=?",
                (plan_tier, mcp_lim, tok_lim, status, datetime.now(UTC).isoformat(), tenant),
            )
            conn.commit()
        logger.info("Updated billing plan tenant=%s plan=%s status=%s", tenant, plan_tier, status)
        return self.get_status(tenant_id=tenant)

    def apply_plan_override(self, req: PlanOverrideDraftRequest) -> TenantEntitlement:
        """Apply an approved manual plan override for req.tenant_id."""
        return self.set_plan_tier(req.tenant_id, req.target_plan, status="active")


DEFAULT_ENTITLEMENT_STORE = EntitlementStore()
get_status = DEFAULT_ENTITLEMENT_STORE.get_status
get_usage = DEFAULT_ENTITLEMENT_STORE.get_usage
check_and_consume_quota = DEFAULT_ENTITLEMENT_STORE.check_and_consume_quota
apply_plan_override = DEFAULT_ENTITLEMENT_STORE.apply_plan_override

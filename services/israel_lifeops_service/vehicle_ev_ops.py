"""EV/vehicle maintenance & energy ledger, renewals & insurance hike detection (Phase 35D)."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from services.israel_lifeops_service.config import wrap_untrusted_data
from shared.schemas_phase35_vehicle import (
    EnergyType,
    InsuranceComparisonResult,
    RenewalAlertLevel,
    VehicleEnergyLog,
    VehicleRecord,
    VehicleRenewalAlert,
    mask_israeli_id,
    mask_license_plate,
)

logger = logging.getLogger(__name__)
DEFAULT_VEHICLE_DB_PATH = "data/israel_vehicle_ops.db"
_SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS vehicles ("
    "vehicle_id TEXT NOT NULL, tenant_id TEXT NOT NULL, nickname TEXT NOT NULL DEFAULT '', "
    "masked_plate TEXT NOT NULL DEFAULT '', energy_type TEXT NOT NULL DEFAULT 'ev', "
    "odometer_km REAL NOT NULL DEFAULT 0.0, test_due_date TEXT, insurance_due_date TEXT, "
    "service_due_date TEXT, insurance_annual_ils REAL NOT NULL DEFAULT 0.0, "
    "updated_at TEXT NOT NULL, PRIMARY KEY (tenant_id, vehicle_id));"
    "CREATE TABLE IF NOT EXISTS vehicle_energy_logs ("
    "log_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, vehicle_id TEXT NOT NULL DEFAULT 'default', "
    "energy_type TEXT NOT NULL DEFAULT 'ev', distance_km REAL NOT NULL, energy_cost_ils REAL NOT NULL, "
    "kwh_or_liters REAL NOT NULL DEFAULT 0.0, cost_per_km_ils REAL NOT NULL, logged_at TEXT NOT NULL);"
    "CREATE INDEX IF NOT EXISTS idx_vehicle_energy_tenant ON vehicle_energy_logs(tenant_id, logged_at);"
)


def _norm_tenant(tenant_id: str | None) -> str:
    return (tenant_id or "default").strip() or "default"


def _mask_pii(text: str) -> str:
    return mask_israeli_id(mask_license_plate(text or ""))


def _classify_renewal(days_remaining: int) -> RenewalAlertLevel:
    return "overdue" if days_remaining < 0 else "d7" if days_remaining <= 7 else "d14" if days_remaining <= 14 else "d30" if days_remaining <= 30 else "ok"


class VehicleOpsStore:
    """Thread-safe SQLite vehicle maintenance & energy ledger isolated by tenant_id."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._explicit_path, self._lock, self._mem_conn = (str(db_path) if db_path is not None else None), threading.Lock(), None
        if self._explicit_path == ":memory:":
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(_SCHEMA_SQL)
            conn.commit()
            self._mem_conn = conn

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._mem_conn is not None:
            yield self._mem_conn
            return
        raw = self._explicit_path or os.getenv("IL_VEHICLE_DB_PATH") or DEFAULT_VEHICLE_DB_PATH
        Path(raw).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(raw, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA_SQL)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def upsert_vehicle(self, rec: VehicleRecord) -> VehicleRecord:
        """Persist vehicle profile with masked license plate strictly under rec.tenant_id."""
        tenant, vid = _norm_tenant(rec.tenant_id), (rec.vehicle_id or "default").strip() or "default"
        masked, now = mask_license_plate(rec.masked_plate), datetime.now(UTC).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO vehicles (vehicle_id, tenant_id, nickname, masked_plate, energy_type, odometer_km, "
                "test_due_date, insurance_due_date, service_due_date, insurance_annual_ils, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(tenant_id, vehicle_id) DO UPDATE SET "
                "nickname=excluded.nickname, masked_plate=excluded.masked_plate, energy_type=excluded.energy_type, "
                "odometer_km=excluded.odometer_km, test_due_date=excluded.test_due_date, "
                "insurance_due_date=excluded.insurance_due_date, service_due_date=excluded.service_due_date, "
                "insurance_annual_ils=excluded.insurance_annual_ils, updated_at=excluded.updated_at",
                (vid, tenant, rec.nickname[:80], masked, rec.energy_type, rec.odometer_km,
                 rec.test_due_date, rec.insurance_due_date, rec.service_due_date, rec.insurance_annual_ils, now),
            )
            conn.commit()
        logger.info("Upserted vehicle tenant=%s vehicle=%s plate=%s", tenant, vid, masked)
        return rec.model_copy(update={"vehicle_id": vid, "tenant_id": tenant, "masked_plate": masked, "updated_at": now})

    def log_energy_session(
        self, distance_km: float, energy_cost_ils: float, tenant_id: str = "default",
        vehicle_id: str = "default", energy_type: EnergyType = "ev", kwh_or_liters: float = 0.0,
    ) -> VehicleEnergyLog:
        """Record charging or fuel session and return computed cost_per_km_ils."""
        if distance_km <= 0:
            raise ValueError("distance_km must be positive")
        tenant, now = _norm_tenant(tenant_id), datetime.now(UTC).isoformat()
        entry = VehicleEnergyLog(
            log_id=f"chg-{uuid4().hex[:12]}", tenant_id=tenant, vehicle_id=vehicle_id,
            energy_type=energy_type, distance_km=round(float(distance_km), 2),
            energy_cost_ils=round(float(energy_cost_ils), 2), kwh_or_liters=round(float(kwh_or_liters), 2),
            cost_per_km_ils=round(float(energy_cost_ils) / float(distance_km), 4), logged_at=now,
        )
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO vehicle_energy_logs (log_id, tenant_id, vehicle_id, energy_type, distance_km, "
                "energy_cost_ils, kwh_or_liters, cost_per_km_ils, logged_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entry.log_id, tenant, entry.vehicle_id, entry.energy_type, entry.distance_km,
                 entry.energy_cost_ils, entry.kwh_or_liters, entry.cost_per_km_ils, now),
            )
            conn.commit()
        return entry

    def get_status(self, tenant_id: str = "default", today: date | None = None) -> dict[str, Any]:
        """Return tenant vehicle profiles, 30/14/7d renewal countdowns, and avg cost/km in ILS."""
        tenant, ref = _norm_tenant(tenant_id), today or datetime.now(UTC).date()
        with self._lock, self._connect() as conn:
            v_rows = conn.execute("SELECT * FROM vehicles WHERE tenant_id = ? ORDER BY updated_at DESC", (tenant,)).fetchall()
            agg = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(distance_km), 0) AS km, "
                "COALESCE(SUM(energy_cost_ils), 0) AS ils FROM vehicle_energy_logs WHERE tenant_id = ?", (tenant,),
            ).fetchone()
        alerts: list[VehicleRenewalAlert] = []
        vehicles: list[dict[str, Any]] = []
        for r in v_rows:
            masked = mask_license_plate(r["masked_plate"])
            vehicles.append({
                "vehicle_id": r["vehicle_id"], "nickname": r["nickname"], "masked_plate": masked,
                "energy_type": r["energy_type"], "odometer_km": float(r["odometer_km"]),
                "test_due_date": r["test_due_date"], "insurance_due_date": r["insurance_due_date"],
                "service_due_date": r["service_due_date"], "insurance_annual_ils": float(r["insurance_annual_ils"]),
            })
            for col, kind in (("test_due_date", "test"), ("insurance_due_date", "insurance"), ("service_due_date", "service")):
                if r[col]:
                    days = (date.fromisoformat(str(r[col])[:10]) - ref).days
                    lvl = _classify_renewal(days)
                    if lvl != "ok":
                        alerts.append(VehicleRenewalAlert(
                            kind=kind, due_date=str(r[col])[:10], days_remaining=days,
                            alert_level=lvl, masked_plate=masked, tenant_id=tenant,
                        ))
        tot_km, tot_ils = float(agg["km"]), float(agg["ils"])
        return {
            "ok": True, "tenant_id": tenant, "vehicles": vehicles, "vehicle_count": len(vehicles),
            "renewal_alerts": [a.model_dump(mode="json") for a in alerts], "energy_sessions": int(agg["cnt"]),
            "total_distance_km": round(tot_km, 2), "total_energy_cost_ils": round(tot_ils, 2),
            "avg_cost_per_km_ils": round(tot_ils / tot_km, 4) if tot_km > 0 else 0.0, "read_only": True,
        }


DEFAULT_VEHICLE_STORE = VehicleOpsStore()


def compare_insurance_renewal(
    previous_ils: float, renewal_ils: float, insurer: str = "", quote_text: str = "",
    tenant_id: str = "default", hike_threshold_pct: float = 10.0,
) -> InsuranceComparisonResult:
    """Compare insurance renewal quote against prior policy and flag hikes > threshold."""
    if previous_ils <= 0:
        raise ValueError("previous_ils must be positive")
    delta = round(float(renewal_ils) - float(previous_ils), 2)
    hike_pct = round((delta / float(previous_ils)) * 100.0, 2)
    hike_alert, label = hike_pct > float(hike_threshold_pct), insurer.strip() or "המבטח"
    wrapped = wrap_untrusted_data(_mask_pii(quote_text)[:400], "insurance_quote")
    summary_he = (
        f"ביטוח {label}: ₪{previous_ils:.0f} -> ₪{renewal_ils:.0f} ({hike_pct:+.1f}%)"
        + (" | התראת התייקרות חריגה!" if hike_alert else " | בטווח סביר")
    )
    logger.info("Insurance compare tenant=%s insurer=%s hike_pct=%.2f alert=%s", _norm_tenant(tenant_id), label, hike_pct, hike_alert)
    return InsuranceComparisonResult(
        tenant_id=_norm_tenant(tenant_id), insurer=insurer.strip(),
        previous_ils=round(float(previous_ils), 2), renewal_ils=round(float(renewal_ils), 2),
        delta_ils=delta, hike_pct=hike_pct, hike_alert=hike_alert, untrusted_source="insurance_quote",
        masked_quote_excerpt=wrapped, summary_he=summary_he, read_only=True,
    )


upsert_vehicle, log_energy_session, get_vehicle_status = (
    DEFAULT_VEHICLE_STORE.upsert_vehicle, DEFAULT_VEHICLE_STORE.log_energy_session, DEFAULT_VEHICLE_STORE.get_status,
)

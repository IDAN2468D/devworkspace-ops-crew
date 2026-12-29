"""Tenant-isolated CRM storage (In-Memory CI store + optional PostgreSQL JSONB backend)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from shared.schemas_phase40_crm import (
    DEAL_STAGES,
    ERROR_ENTITY_NOT_FOUND,
    CRMActivity,
    CRMCompany,
    CRMContact,
    CRMDeal,
    CRMEntityNotFoundError,
    CRMLead,
    CRMPipelineSummary,
    DealStage,
    redact_crm_pii,
    validate_deal_stage,
)

logger = logging.getLogger(__name__)
_SCHEMA_SQL = """CREATE TABLE IF NOT EXISTS crm_records (
  tenant_id TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL,
  payload JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (tenant_id, kind, id)
);"""


def _tid(tenant_id: str | None) -> str: return (tenant_id or "default").strip() or "default"
def _now() -> datetime: return datetime.now(UTC)


class CRMStore:
    """Strict tenant_id-isolated store for companies, contacts, leads, deals, and activities."""

    def __init__(self, database_url: str = "", *, seed_demo: bool = True) -> None:
        self._db_url = (database_url or "").strip()
        self._use_pg = self._db_url.startswith(("postgresql://", "postgres://", "postgresql+psycopg://"))
        self._lock = RLock()
        self._companies: dict[tuple[str, str], CRMCompany] = {}
        self._contacts: dict[tuple[str, str], CRMContact] = {}
        self._leads: dict[tuple[str, str], CRMLead] = {}
        self._deals: dict[tuple[str, str], CRMDeal] = {}
        self._activities: dict[tuple[str, str], CRMActivity] = {}
        if self._use_pg:
            self._init_pg()
        elif seed_demo:
            self._seed_default_tenant()

    def _pg_dsn(self) -> str:
        return self._db_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _init_pg(self) -> None:
        import psycopg

        with psycopg.connect(self._pg_dsn(), autocommit=True) as conn:
            conn.execute(_SCHEMA_SQL)
            rows = conn.execute("SELECT tenant_id, kind, payload FROM crm_records").fetchall()
        for tid, kind, raw in rows:
            data = json.loads(raw) if isinstance(raw, str) else raw
            self._put_mem(tid, kind, data)

    def _put_mem(self, tid: str, kind: str, data: dict[str, Any]) -> None:
        spec = {"company": (CRMCompany, "company_id", self._companies), "contact": (CRMContact, "contact_id", self._contacts), "lead": (CRMLead, "lead_id", self._leads), "deal": (CRMDeal, "deal_id", self._deals), "activity": (CRMActivity, "activity_id", self._activities)}.get(kind)
        if spec:
            cls, pk, bucket = spec
            obj = cls.model_validate(data); bucket[(tid, getattr(obj, pk))] = obj  # noqa: E702

    def _persist_pg(self, tid: str, kind: str, obj_id: str, model: Any) -> None:
        if not self._use_pg:
            return
        import psycopg

        with psycopg.connect(self._pg_dsn(), autocommit=True) as conn:
            conn.execute(
                "INSERT INTO crm_records(tenant_id, kind, id, payload, updated_at) VALUES (%s,%s,%s,%s::jsonb,NOW()) "
                "ON CONFLICT (tenant_id, kind, id) DO UPDATE SET payload=EXCLUDED.payload, updated_at=NOW()",
                (tid, kind, obj_id, model.model_dump_json()),
            )

    def _seed_default_tenant(self) -> None:
        c1 = CRMCompany(company_id="cmp_acme", tenant_id="default", name="Acme Cloud IL", domain="acme.example", industry="SaaS")
        c2 = CRMCompany(company_id="cmp_north", tenant_id="default", name="NorthStar FinTech", domain="northstar.example", industry="FinTech")
        self._companies[("default", c1.company_id)], self._companies[("default", c2.company_id)] = c1, c2
        p1 = CRMContact(contact_id="cnt_dana", tenant_id="default", company_id=c1.company_id, full_name="Dana Levi", email="dana@acme.example", title="VP Engineering")
        self._contacts[("default", p1.contact_id)] = p1
        self._leads[("default", "lead_001")] = CRMLead(lead_id="lead_001", tenant_id="default", name="Noa Cohen", company_name="Acme Cloud IL", source="inbound", estimated_value=24000, notes="Interested in annual Ops Crew pilot.")
        self._leads[("default", "lead_002")] = CRMLead(lead_id="lead_002", tenant_id="default", name="Eitan Mizrahi", company_name="NorthStar FinTech", source="referral", estimated_value=68000, notes="Requested security & SOC2 walkthrough.")
        for d in (
            CRMDeal(deal_id="deal_101", tenant_id="default", title="Acme Annual Platform", company_id=c1.company_id, company_name=c1.name, contact_id=p1.contact_id, stage=DealStage.QUALIFIED, value=32000, owner="sales-il"),
            CRMDeal(deal_id="deal_102", tenant_id="default", title="NorthStar Enterprise Rollout", company_id=c2.company_id, company_name=c2.name, stage=DealStage.PROPOSAL, value=75000, owner="sales-il"),
            CRMDeal(deal_id="deal_103", tenant_id="default", title="Orbital DevOps Renewal", company_name="Orbital Labs", stage=DealStage.NEGOTIATION, value=18500, owner="sales-il"),
        ):
            self._deals[("default", d.deal_id)] = d
        self._activities[("default", "act_101")] = CRMActivity(activity_id="act_101", tenant_id="default", entity_type="deal", entity_id="deal_101", activity_type="meeting", summary="Discovery call completed; technical POC approved.")

    def reset(self, *, seed_demo: bool = False) -> None:
        with self._lock:
            self._companies.clear(); self._contacts.clear(); self._leads.clear(); self._deals.clear(); self._activities.clear()  # noqa: E702
            if seed_demo:
                self._seed_default_tenant()

    def create_lead(self, tenant_id: str, data: dict[str, Any]) -> CRMLead:
        tid = _tid(tenant_id)
        lead = CRMLead.model_validate({**data, "tenant_id": tid})
        with self._lock:
            self._leads[(tid, lead.lead_id)] = lead
            self._persist_pg(tid, "lead", lead.lead_id, lead)
        safe_name, _ = redact_crm_pii(lead.name)
        logger.info("crm lead created tenant=%s id=%s name=%s", tid, lead.lead_id, safe_name)
        return lead

    def get_lead(self, tenant_id: str, lead_id: str) -> CRMLead:
        lead = self._leads.get((_tid(tenant_id), lead_id))
        if lead is None:
            raise CRMEntityNotFoundError(f"{ERROR_ENTITY_NOT_FOUND}: lead '{lead_id}' not found.")
        return lead

    def list_leads(self, tenant_id: str, *, status: str | None = None, limit: int = 50) -> list[CRMLead]:
        tid = _tid(tenant_id)
        rows = [v for (t, _), v in self._leads.items() if t == tid and (not status or v.status.lower() == status.lower())]
        return sorted(rows, key=lambda x: x.updated_at, reverse=True)[:max(1, min(limit, 200))]

    def create_deal(self, tenant_id: str, data: dict[str, Any]) -> CRMDeal:
        tid = _tid(tenant_id)
        if "stage" in data:
            validate_deal_stage(data["stage"])
        deal = CRMDeal.model_validate({**data, "tenant_id": tid})
        with self._lock:
            self._deals[(tid, deal.deal_id)] = deal
            self._persist_pg(tid, "deal", deal.deal_id, deal)
        return deal

    def get_deal(self, tenant_id: str, deal_id: str) -> CRMDeal:
        deal = self._deals.get((_tid(tenant_id), deal_id))
        if deal is None:
            raise CRMEntityNotFoundError(f"{ERROR_ENTITY_NOT_FOUND}: deal '{deal_id}' not found.")
        return deal

    def list_deals(self, tenant_id: str, *, stage: str | None = None, limit: int = 100) -> list[CRMDeal]:
        tid, st = _tid(tenant_id), (validate_deal_stage(stage).value if stage else None)
        rows = [v for (t, _), v in self._deals.items() if t == tid and (not st or v.stage.value == st)]
        return sorted(rows, key=lambda x: x.updated_at, reverse=True)[:max(1, min(limit, 200))]

    def transition_deal_stage(self, tenant_id: str, deal_id: str, stage: Any, *, actor: str = "system", note: str = "") -> tuple[CRMDeal, CRMActivity]:
        tid, new_stage = _tid(tenant_id), validate_deal_stage(stage)
        with self._lock:
            deal = self.get_deal(tid, deal_id)
            old_stage = deal.stage
            updated = deal.model_copy(update={"stage": new_stage, "updated_at": _now()})
            self._deals[(tid, deal_id)] = updated
            self._persist_pg(tid, "deal", deal_id, updated)
        summary = f"Stage changed {old_stage.value} -> {new_stage.value}" + (f": {note}" if note else "")
        activity = self.add_activity(tid, {"entity_type": "deal", "entity_id": deal_id, "activity_type": "note", "summary": summary, "actor": actor})
        return updated, activity

    def add_activity(self, tenant_id: str, data: dict[str, Any]) -> CRMActivity:
        tid = _tid(tenant_id)
        act = CRMActivity.model_validate({**data, "tenant_id": tid})
        with self._lock:
            self._activities[(tid, act.activity_id)] = act
            self._persist_pg(tid, "activity", act.activity_id, act)
        return act

    def list_timeline(self, tenant_id: str, *, entity_id: str | None = None, limit: int = 50) -> list[CRMActivity]:
        tid = _tid(tenant_id)
        rows = [v for (t, _), v in self._activities.items() if t == tid and (not entity_id or v.entity_id == entity_id)]
        return sorted(rows, key=lambda x: x.created_at, reverse=True)[:max(1, min(limit, 200))]

    def get_pipeline(self, tenant_id: str) -> CRMPipelineSummary:
        tid = _tid(tenant_id)
        deals = self.list_deals(tid, limit=200)
        stages = {st: {"count": 0, "value": 0.0, "deal_ids": []} for st in DEAL_STAGES}
        for d in deals:
            bucket = stages[d.stage.value]
            bucket["count"] += 1; bucket["value"] = round(bucket["value"] + float(d.value), 2); bucket["deal_ids"].append(d.deal_id)  # noqa: E702
        return CRMPipelineSummary(tenant_id=tid, total_deals=len(deals), total_value=round(sum(float(d.value) for d in deals), 2), stages=stages, deals=deals)

    def search(self, tenant_id: str, query: str, *, limit: int = 30) -> dict[str, Any]:
        tid, q = _tid(tenant_id), (query or "").strip().lower()
        leads = [x for x in self.list_leads(tid, limit=200) if not q or q in f"{x.name} {x.company_name} {x.notes}".lower()][:limit]
        deals = [x for x in self.list_deals(tid, limit=200) if not q or q in f"{x.title} {x.company_name} {x.notes}".lower()][:limit]
        acts = [x for x in self.list_timeline(tid, limit=200) if not q or q in x.summary.lower()][:limit]
        return {"tenant_id": tid, "query": query, "leads": [x.model_dump(mode="json") for x in leads], "deals": [x.model_dump(mode="json") for x in deals], "activities": [x.model_dump(mode="json") for x in acts]}

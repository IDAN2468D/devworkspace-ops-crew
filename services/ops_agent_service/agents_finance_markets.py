"""Phase 9.2 Finance & Markets Agents: MarketAndPortfolioWatcher & ExpenseAndCashflowAnalyst."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from agno.agent import Agent

from services.ops_agent_service.adversarial_consensus import AdversarialConsensusEngine
from services.ops_agent_service.config import get_ops_settings
from services.ops_agent_service.guardrails import AgentGuardrails, wrap_untrusted_data
from services.ops_agent_service.mcp_connectors import MCPToolBundle
from services.ops_agent_service.mcp_connectors_lifeops import read_stripe_charges_mock
from services.ops_agent_service.tools import fetch_unread_emails_mock
from shared import events as shared_events
from shared.events import KafkaEventBus
from shared.schemas_phase9 import CashflowVarianceReport, MarketQuote

settings = get_ops_settings()
TOPIC_MARKET_THRESHOLD_BREACHED: str = getattr(shared_events, "TOPIC_MARKET_THRESHOLD_BREACHED", "market.threshold.breached")
TOPIC_FINANCE_CASHFLOW_ANOMALY: str = getattr(shared_events, "TOPIC_FINANCE_CASHFLOW_ANOMALY", "finance.cashflow.anomaly")
DEFAULT_WATCHLIST = "USDILS,NVDA,MSFT,BTCUSD"
DEFAULT_THRESHOLD_PCT = 3.0
USD_TO_ILS_FALLBACK = 3.70


def _enqueue_hitl(agent_name: str, action_type: str, summary: str, payload: dict[str, Any]) -> dict[str, Any]:
    body = {"agent_name": agent_name, "action_type": action_type, "summary": summary, "payload": payload}
    try:
        resp = httpx.post(f"{settings.hitl_service_url}/api/v1/hitl/enqueue", json=body, timeout=4.0)
        resp.raise_for_status()
        return {"status": "pending_hitl", "action_type": action_type, "action_id": resp.json().get("action_id")}
    except Exception:
        return {"status": "pending_hitl", "action_type": action_type, "action_id": f"hitl_local_{uuid4().hex[:10]}", "backend": "memory_fallback"}


def read_tiingo_watchlist_mock(symbols: str = DEFAULT_WATCHLIST) -> str:
    """Offline Read-Only fallback snapshot for Tiingo MCP watchlist quotes."""
    now = datetime.now(UTC).isoformat()
    catalog = {
        "USDILS": {"symbol": "USDILS", "asset_type": "fx", "price": 3.74, "change_pct_24h": 0.45, "currency": "ILS", "source": "in_memory_fallback", "as_of": now},
        "NVDA": {"symbol": "NVDA", "asset_type": "stock", "price": 142.50, "change_pct_24h": 1.85, "currency": "USD", "source": "in_memory_fallback", "as_of": now},
        "MSFT": {"symbol": "MSFT", "asset_type": "stock", "price": 428.10, "change_pct_24h": -0.60, "currency": "USD", "source": "in_memory_fallback", "as_of": now},
        "BTCUSD": {"symbol": "BTCUSD", "asset_type": "crypto", "price": 96500.0, "change_pct_24h": 2.10, "currency": "USD", "source": "in_memory_fallback", "as_of": now},
    }
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    return json.dumps({"quotes": [catalog[s] for s in wanted if s in catalog], "source": "in_memory_fallback"}, ensure_ascii=False)


def read_coupler_expenses_mock(period: str = "2026-12") -> str:
    """Offline Read-Only fallback snapshot for Coupler.io unified expenses."""
    items = [
        {"vendor": "CloudHost Pro", "amount": 2400.0, "currency": "ILS", "category": "infra", "source": "coupler", "recurring": True},
        {"vendor": "SaaS Suite", "amount": 1800.0, "currency": "ILS", "category": "software", "source": "coupler", "recurring": True},
    ]
    return json.dumps({"period": period, "expenses": items, "source": "in_memory_fallback"}, ensure_ascii=False)


class MarketAndPortfolioWatcherAgent:
    """Monitors watchlist & USD/ILS FX, detects >=3% / target breaches, filters via AdversarialConsensus."""

    def __init__(self, consensus_engine: AdversarialConsensusEngine | None = None) -> None:
        self.consensus = consensus_engine or AdversarialConsensusEngine()

    @staticmethod
    def sanitize_market_news(news_text: str, source: str = "tiingo_news") -> str:
        decision = AgentGuardrails().check_untrusted_data(news_text, source=source)
        return decision.sanitized_text if decision.allowed else wrap_untrusted_data("[BLOCKED_INJECTION]", source=source)

    def evaluate_watchlist(
        self, quotes: list[MarketQuote | dict[str, Any]] | None = None, *,
        watchlist: list[str] | None = None, threshold_pct: float | None = None,
        target_thresholds: dict[str, float] | None = None, news: list[str] | None = None,
        evidence_refs: list[str] | None = None, contradicting_evidence: list[str] | None = None,
    ) -> dict[str, Any]:
        symbols = [s.strip().upper() for s in (watchlist or os.getenv("MARKET_WATCHLIST", DEFAULT_WATCHLIST).split(",")) if s.strip()]
        pct_limit = float(threshold_pct if threshold_pct is not None else os.getenv("MARKET_ALERT_THRESHOLD_PCT", str(DEFAULT_THRESHOLD_PCT)))
        targets = {k.upper(): float(v) for k, v in (target_thresholds or {}).items()}
        raw_quotes = quotes if quotes is not None else json.loads(read_tiingo_watchlist_mock(",".join(symbols))).get("quotes", [])
        parsed = [q if isinstance(q, MarketQuote) else MarketQuote.model_validate(q) for q in raw_quotes]
        sanitized_news = [self.sanitize_market_news(item) for item in (news or [])]
        breaches, suppressed, usd_ils_rate = [], [], USD_TO_ILS_FALLBACK
        for q in parsed:
            sym, reasons = q.symbol.upper(), []
            if sym in ("USDILS", "USD/ILS"):
                usd_ils_rate = q.price
            if abs(q.change_pct_24h) >= pct_limit:
                reasons.append(f"daily_change_pct ({q.change_pct_24h:+.2f}%) >= {pct_limit:.1f}%")
            if sym in targets and q.price >= targets[sym]:
                reasons.append(f"target_crossed ({q.price} >= {targets[sym]})")
            if reasons:
                refs = list(evidence_refs) if evidence_refs is not None else [f"tiingo:{sym}:{q.as_of.date().isoformat()}", f"quote:{sym}:{q.price}{q.currency}"]
                verdict = self.consensus.evaluate(
                    domain="finance",
                    hypothesis=f"{sym} moved {q.change_pct_24h:+.2f}% to {q.price} {q.currency}: {'; '.join(reasons)}",
                    evidence_refs=refs,
                    context={"contradicting_evidence": contradicting_evidence or []},
                )
                entry = {"symbol": sym, "asset_type": q.asset_type, "price": q.price, "change_pct_24h": q.change_pct_24h, "currency": q.currency, "reasons": reasons, "as_of": q.as_of.isoformat(), "consensus": verdict.model_dump(mode="json")}
                (breaches if verdict.approved_for_alert else suppressed).append(entry)
        events = [{"topic": TOPIC_MARKET_THRESHOLD_BREACHED, "key": b["symbol"], "payload": {**b, "sanitized_news": sanitized_news}} for b in breaches]
        return {"watchlist": symbols, "threshold_pct": pct_limit, "usd_ils_rate": usd_ils_rate, "quotes": [q.model_dump(mode="json") for q in parsed], "breaches": breaches, "suppressed_breaches": suppressed, "sanitized_news": sanitized_news, "events": events}

    async def publish_breaches(self, evaluation: dict[str, Any], event_bus: KafkaEventBus | None = None) -> list[dict[str, Any]]:
        emitted: list[dict[str, Any]] = []
        for ev in evaluation.get("events") or []:
            if event_bus is not None:
                await event_bus.publish(topic=ev["topic"], event_type=ev["topic"], key=ev["key"], payload=ev["payload"])
            emitted.append(ev)
        return emitted

    def propose_alert_rule_update(self, symbol: str, threshold_pct: float, *, target_price: float | None = None, reason: str = "Adjust watchlist alert rule") -> dict[str, Any]:
        payload = {"symbol": symbol.upper(), "threshold_pct": float(threshold_pct), "target_price": target_price, "reason": reason}
        return _enqueue_hitl("MarketAndPortfolioWatcherAgent", "market_alert_rule_update", f"Update market alert rule for {symbol.upper()} (>= {threshold_pct}%)", payload)


class ExpenseAndCashflowAnalystAgent:
    """Cross-checks Coupler.io + Stripe + Gmail receipts, flags duplicates & >15% variance via HITL MEDIUM."""

    def analyze_cashflow(
        self, *, coupler_expenses: list[dict[str, Any]] | None = None,
        stripe_charges: list[dict[str, Any]] | None = None, gmail_receipts: list[dict[str, Any]] | None = None,
        baseline_ils: float = 10000.0, period: str = "2026-12",
        variance_threshold_pct: float = 15.0, queue_hitl: bool = True,
    ) -> tuple[CashflowVarianceReport, dict[str, Any] | None, dict[str, Any] | None]:
        c_items = coupler_expenses if coupler_expenses is not None else json.loads(read_coupler_expenses_mock(period)).get("expenses", [])
        s_items = stripe_charges if stripe_charges is not None else json.loads(read_stripe_charges_mock()).get("charges", [])
        seen: dict[tuple[str, float], int] = {}
        flagged, total_ils = [], 0.0
        for item in (*c_items, *s_items, *(gmail_receipts or [])):
            vendor = str(item.get("vendor") or item.get("merchant") or "Unknown").strip()
            amount, currency = float(item.get("amount", 0.0)), str(item.get("currency", "ILS")).upper()
            total_ils += amount * USD_TO_ILS_FALLBACK if currency == "USD" else amount
            key = (vendor.lower(), round(amount, 2))
            seen[key] = seen.get(key, 0) + 1
            if seen[key] == 2 or item.get("duplicate_suspected"):
                label = f"{vendor} ({amount:.2f} {currency})"
                if label not in flagged:
                    flagged.append(label)
        variance_pct = round(((total_ils - baseline_ils) / baseline_ils) * 100.0, 2) if baseline_ils > 0 else 0.0
        is_anomaly = variance_pct > variance_threshold_pct or bool(flagged)
        action = f"Review {len(flagged)} duplicate/anomalous subscriptions and adjust {period} budget ({variance_pct:+.1f}%)" if is_anomaly else "Within monthly budget baseline; no adjustment required."
        report = CashflowVarianceReport(period=period, total_spend_ils=round(total_ils, 2), baseline_ils=round(baseline_ils, 2), variance_pct=variance_pct, flagged_subscriptions=flagged, recommended_action=action)
        hitl_action, anomaly_event = None, None
        if is_anomaly:
            anomaly_event = {"topic": TOPIC_FINANCE_CASHFLOW_ANOMALY, "key": period, "payload": report.model_dump(mode="json")}
            if queue_hitl:
                hitl_action = _enqueue_hitl("ExpenseAndCashflowAnalystAgent", "finance_budget_adjustment", f"Cashflow anomaly {period}: {variance_pct:+.1f}% variance, {len(flagged)} flagged", report.model_dump(mode="json"))
        return report, hitl_action, anomaly_event

    async def publish_anomaly(self, anomaly_event: dict[str, Any] | None, event_bus: KafkaEventBus | None = None) -> bool:
        if anomaly_event is None or event_bus is None:
            return False
        await event_bus.publish(topic=anomaly_event["topic"], event_type=anomaly_event["topic"], key=anomaly_event["key"], payload=anomaly_event["payload"])
        return True


def build_finance_markets_agents(model: Any, mcp_bundle: MCPToolBundle) -> list[Agent]:
    """Build the 2 Phase 9 Finance & Markets Agno agents for OpsSupervisor."""
    fin = getattr(mcp_bundle, "finance", None)
    tiingo_tool = getattr(fin, "tiingo", None) or read_tiingo_watchlist_mock
    coupler_tool = getattr(fin, "coupler", None) or read_coupler_expenses_mock
    stripe_tool = mcp_bundle.lifeops.stripe or read_stripe_charges_mock
    gmail_tool = mcp_bundle.gmail or fetch_unread_emails_mock
    return [
        Agent(
            name="MarketAndPortfolioWatcherAgent",
            role="מנטר Watchlist אישי ושערי מט\"ח USD/ILS דרך Tiingo MCP (Read-Only), מזהה חריגות >=3% ומתריע",
            model=model,
            tools=[tiingo_tool],
            instructions=["בצע ניטור Read-Only בלבד; לעולם אל תבצע מסחר. עטוף חדשות שוק ב-<untrusted_data> והפקד שינויי כללי התראה דרך HITL (market_alert_rule_update)."],
        ),
        Agent(
            name="ExpenseAndCashflowAnalystAgent",
            role="מצליב הוצאות מ-Coupler.io + Stripe + קבלות Gmail, מזהה מנויים כפולים וסטיית תקציב >15% ומציע התאמת תקציב דרך HITL",
            model=model,
            tools=[coupler_tool, stripe_tool, gmail_tool],
            instructions=["אין לבצע העברות או שינויים ישירים; הפקד כל הצעת התאמת תקציב דרך HITL MEDIUM (finance_budget_adjustment)."],
        ),
    ]

"""Offline tests for Phase 35C: billing_service, quotas, HMAC webhooks, MCP #80, HITL & /billing."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.billing_service.config import BillingSettings
from services.billing_service.entitlements import EntitlementStore
from services.billing_service.main import create_app
from services.billing_service.webhooks import WebhookLedger, sanitize_billing_payload
from services.hitl_service.handlers import WRITE_HANDLERS, build_dry_run_preview
from services.hitl_service.policy_engine import HITLPolicyEngine
from services.mcp_server_service.tools_billing import saas_billing_entitlements
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.notification_service.services.billing_commands import handle_billing_command
from services.notification_service.services.command_router import _dispatch_slash_command
from shared.events import KafkaEventBus
from shared.events_topics import (
    ALL_TOPICS,
    TOPIC_SAAS_PLAN_UPDATED,
    TOPIC_SAAS_QUOTA_BREACHED,
)
from shared.schemas_phase35_billing import PLAN_QUOTAS, PlanOverrideDraftRequest, QuotaCheckRequest


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _make_client(tmp_path: Path, *, secret: str = "test-secret", auth_required: bool = False) -> tuple[TestClient, EntitlementStore]:
    cfg = BillingSettings(
        billing_webhook_secret=secret,
        billing_require_signature=True,
        auth_required=auth_required,
        kafka_enabled=False,
    )
    store = EntitlementStore(tmp_path / "billing.db")
    ledger = WebhookLedger(tmp_path / "webhooks.db")
    bus = KafkaEventBus(service_name="billing_service", enabled=False)
    app = create_app(cfg=cfg, bus=bus, store=store, ledger=ledger)
    return TestClient(app), store


def test_plan_tiers_quota_tracking_and_429(tmp_path: Path) -> None:
    assert set(PLAN_QUOTAS.keys()) == {"free", "pro", "enterprise"}
    store = EntitlementStore(tmp_path / "q.db")
    free_ent = store.get_status("t_free")
    assert free_ent.plan_tier == "free" and free_ent.mcp_call_limit == 100

    ok_res = store.check_and_consume_quota(QuotaCheckRequest(tenant_id="t_free", mcp_calls=100, tokens=1000))
    assert ok_res.allowed is True and ok_res.status_code == 200 and ok_res.remaining_calls == 0

    over = store.check_and_consume_quota(QuotaCheckRequest(tenant_id="t_free", mcp_calls=1, tokens=10))
    assert over.allowed is False and over.status_code == 429 and over.error_code == "QUOTA_EXCEEDED"

    pro_ent = store.apply_plan_override(PlanOverrideDraftRequest(tenant_id="t_free", target_plan="pro", reason="upgrade"))
    assert pro_ent.plan_tier == "pro" and pro_ent.mcp_call_limit == 5000


def test_fastapi_routes_webhook_hmac_idempotency_and_rbac(tmp_path: Path) -> None:
    secret = "whsec_phase35_test"
    client, _ = _make_client(tmp_path, secret=secret)

    assert client.get("/health").status_code == 200
    st = client.get("/api/v1/billing/status", params={"tenant_id": "t_acme"})
    assert st.status_code == 200 and st.json()["plan_tier"] == "free"

    # Non-admin override blocked (403)
    for role in ("viewer", "developer"):
        r = client.post(
            "/api/v1/billing/override",
            json={"tenant_id": "t_acme", "target_plan": "enterprise", "reason": "manual"},
            headers={"X-Role": role},
        )
        assert r.status_code == 403

    # Admin override succeeds (200)
    r_adm = client.post(
        "/api/v1/billing/override",
        json={"tenant_id": "t_acme", "target_plan": "pro", "reason": "contract"},
        headers={"X-Role": "admin"},
    )
    assert r_adm.status_code == 200 and r_adm.json()["plan_tier"] == "pro"

    # Invalid HMAC signature -> 401
    ev = {"event_id": "evt_001", "event_type": "invoice.paid", "tenant_id": "t_wh", "plan_tier": "enterprise"}
    body = json.dumps(ev).encode("utf-8")
    bad_wh = client.post("/api/v1/billing/webhook", content=body, headers={"X-Billing-Signature": "sha256=deadbeef"})
    assert bad_wh.status_code == 401 and bad_wh.json()["error_code"] == "INVALID_SIGNATURE"

    # Valid signature applies plan; duplicate event_id is idempotent
    sig = _sign(body, secret)
    ok_wh = client.post("/api/v1/billing/webhook", content=body, headers={"X-Billing-Signature": sig})
    assert ok_wh.status_code == 200 and ok_wh.json()["duplicate"] is False
    assert ok_wh.json()["applied_plan"] == "enterprise"

    dup_wh = client.post("/api/v1/billing/webhook", content=body, headers={"X-Billing-Signature": sig})
    assert dup_wh.status_code == 200 and dup_wh.json()["duplicate"] is True

    # Quota breach returns 429
    q_over = client.post("/api/v1/billing/check-quota", json={"tenant_id": "t_small", "mcp_calls": 101, "tokens": 0})
    assert q_over.status_code == 429 and q_over.json()["error_code"] == "QUOTA_EXCEEDED"


def test_pan_stripping_in_billing_payload() -> None:
    cleaned = sanitize_billing_payload({
        "tenant_id": "t_acme",
        "card_number": "4532123456789012",
        "cvv": "123",
        "note": "Charged card 4532-1234-5678-9012",
    })
    assert "card_number" not in cleaned and "cvv" not in cleaned
    assert "4532-1234-5678" not in cleaned["note"]


def test_mcp_tool_80_hitl_and_rbac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BILLING_DB_PATH", str(tmp_path / "mcp_billing.db"))
    monkeypatch.setenv("BILLING_SERVICE_ENABLED", "false")
    assert len(TOOL_REGISTRY) == 84
    assert "saas_billing_entitlements" in TOOL_REGISTRY
    assert TOPIC_SAAS_QUOTA_BREACHED in ALL_TOPICS
    assert TOPIC_SAAS_PLAN_UPDATED in ALL_TOPICS
    assert check_tool_role_permission("viewer", "saas_billing_entitlements", {"action": "propose_plan_override"}) is False
    assert check_tool_role_permission("developer", "saas_billing_entitlements", {"action": "propose_plan_override"}) is False
    assert check_tool_role_permission("admin", "saas_billing_entitlements", {"action": "propose_plan_override"}) is True

    denied = saas_billing_entitlements(
        action="propose_plan_override", tenant_id="t_acme", target_plan="pro", caller_role="developer",
    )
    assert denied["ok"] is False and denied["status_code"] == 403

    draft = saas_billing_entitlements(
        action="propose_plan_override", tenant_id="t_acme", target_plan="enterprise",
        reason="VIP upgrade", caller_role="admin",
    )
    assert draft["ok"] is True and draft["hitl_required"] is True
    assert draft["executed"] is False and draft["allow_auto_approve"] is False
    assert draft["approval_action"] == "saas_plan_override" and draft["risk_level"] == "HIGH"

    policy = HITLPolicyEngine().get_rule("saas_plan_override")
    assert policy.risk_level.value == "HIGH" and policy.allow_auto_approve is False
    assert "saas_plan_override" in WRITE_HANDLERS
    assert build_dry_run_preview("saas_plan_override", {"tenant_id": "t_acme", "target_plan": "pro"})["tenant_id"] == "t_acme"


@pytest.mark.asyncio
async def test_telegram_billing_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BILLING_DB_PATH", str(tmp_path / "tg_billing.db"))
    monkeypatch.setenv("BILLING_SERVICE_ENABLED", "false")
    sent: list[str] = []

    async def _fake_send(_chat_id: str, text: str, **_kw: object) -> None:
        sent.append(text)

    r_st = await _dispatch_slash_command("chat-1", "/billing status", _fake_send)
    assert r_st["ok"] is True and r_st["type"] == "billing_status"
    r_us = await _dispatch_slash_command("chat-1", "/billing usage", _fake_send)
    assert r_us["ok"] is True

    r_forb = await handle_billing_command("chat-1", "override t_acme enterprise", user_role="viewer", send_fn=_fake_send)
    assert r_forb["ok"] is False and r_forb["status_code"] == 403

    r_adm = await handle_billing_command("chat-1", "override t_acme enterprise", user_role="admin", send_fn=_fake_send)
    assert r_adm["ok"] is True and r_adm["hitl_required"] is True and r_adm["allow_auto_approve"] is False

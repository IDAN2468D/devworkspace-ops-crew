"""Tests for Phase 31: SaaS Multi-Tenant Onboarding, BYOK Vault & MCP #72-#73."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from cryptography.fernet import InvalidToken
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from services.api_gateway import main as gw_main
from services.auth_service import main as auth_main
from services.auth_service.db import AuthBase
from services.auth_service.tenant_models import TenantInviteModel, TenantSecretModel
from services.auth_service.vault_crypto import decrypt_secret, encrypt_secret, mask_secret
from services.mcp_server_service.tools_registry import TOOL_REGISTRY, check_tool_role_permission
from services.mcp_server_service.tools_saas_tenant import saas_tenant_provision, saas_vault_manage
from shared.auth_utils import create_jwt_token
from shared.events_topics import TOPIC_SAAS_SECRET_ROTATED, TOPIC_SAAS_TENANT_PROVISIONED


@pytest.fixture()
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_url = f"sqlite:///{tmp_path / 'auth_p31.db'}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    AuthBase.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    events: list[tuple[str, dict[str, Any]]] = []

    async def fake_publish(topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        events.append((topic, payload))

    monkeypatch.setenv("SAAS_VAULT_MASTER_KEY", "test-master-key-phase31-strong-secret")
    monkeypatch.setattr(auth_main, "get_auth_session", session_factory)
    monkeypatch.setattr(auth_main.event_bus, "publish", fake_publish)
    return session_factory, events


def _hdr(user_id: str, *, role: str = "developer", tenant_id: str = "t_home", email: str | None = None) -> dict[str, str]:
    token = create_jwt_token(
        sub=user_id, secret_key=auth_main.settings.jwt_secret_key,
        algorithm=auth_main.settings.jwt_algorithm, role=role, tenant_id=tenant_id,
        extra_claims={"email": email or f"{user_id}@example.com"},
    )
    return {"Authorization": f"Bearer {token}"}


def test_tenant_provision_duplicate_and_cross_tenant_block(auth_env):
    _, events = auth_env
    client = TestClient(auth_main.app)

    r1 = client.post("/api/v1/tenants", json={"name": "Acme Ops", "slug": "acme-ops"}, headers=_hdr("u_owner"))
    assert r1.status_code == 201
    body = r1.json()
    assert body["slug"] == "acme-ops" and body["plan_tier"] == "free" and body["creator_role"] == "owner"
    tid = body["tenant_id"]
    assert any(t == TOPIC_SAAS_TENANT_PROVISIONED and p["tenant_id"] == tid for t, p in events)

    r_dup = client.post("/api/v1/tenants", json={"name": "Acme 2", "slug": "acme-ops"}, headers=_hdr("u_owner"))
    assert r_dup.status_code == 409 and "TENANT_SLUG_CONFLICT" in r_dup.text

    r_cross_get = client.get(f"/api/v1/tenants/{tid}", headers=_hdr("u_outsider", tenant_id="t_other"))
    assert r_cross_get.status_code == 403 and "TENANT_ACCESS_DENIED" in r_cross_get.text

    r_cross_inv = client.post(
        f"/api/v1/tenants/{tid}/invites", json={"email": "x@y.com", "role": "viewer"},
        headers=_hdr("u_outsider", tenant_id="t_other"),
    )
    assert r_cross_inv.status_code == 403 and "TENANT_ACCESS_DENIED" in r_cross_inv.text


def test_invite_lifecycle_replay_and_expired_410(auth_env):
    session_factory, _ = auth_env
    client = TestClient(auth_main.app)
    tid = client.post("/api/v1/tenants", json={"name": "Beta Org", "slug": "beta-org"}, headers=_hdr("u_owner")).json()["tenant_id"]

    inv_r = client.post(f"/api/v1/tenants/{tid}/invites", json={"email": "dev@beta.io", "role": "developer"}, headers=_hdr("u_owner"))
    assert inv_r.status_code == 201
    token = inv_r.json()["invite_token"]

    acc = client.post(f"/api/v1/tenants/invites/{token}/accept", headers=_hdr("u_dev", tenant_id="t_else"))
    assert acc.status_code == 200 and acc.json()["accepted"] is True and acc.json()["role"] == "developer"

    acc_replay = client.post(f"/api/v1/tenants/invites/{token}/accept", headers=_hdr("u_dev2"))
    assert acc_replay.status_code == 410 and "INVITE_EXPIRED_OR_USED" in acc_replay.text

    exp_r = client.post(f"/api/v1/tenants/{tid}/invites", json={"email": "old@beta.io", "role": "viewer"}, headers=_hdr("u_owner"))
    exp_tok = exp_r.json()["invite_token"]
    with session_factory() as s:
        row = s.scalar(select(TenantInviteModel).where(TenantInviteModel.invite_token == exp_tok))
        row.expires_at = datetime.now(UTC) - timedelta(hours=1)
        s.commit()
    assert client.post(f"/api/v1/tenants/invites/{exp_tok}/accept", headers=_hdr("u_old")).status_code == 410


def test_vault_encryption_zero_plaintext_and_hitl_gate(auth_env):
    session_factory, events = auth_env
    client = TestClient(auth_main.app)
    tid = client.post("/api/v1/tenants", json={"name": "Acme Vault", "slug": "acme-vault"}, headers=_hdr("u_owner")).json()["tenant_id"]
    raw_secret = "ghp_1234567890abcdef"
    new_secret = "ghp_ZZZZ99990000WXYZ"

    ct = encrypt_secret(tid, raw_secret, master_key="test-master-key-phase31-strong-secret")
    assert raw_secret not in ct and decrypt_secret(tid, ct, master_key="test-master-key-phase31-strong-secret") == raw_secret
    with pytest.raises(InvalidToken):
        decrypt_secret("t_other", ct, master_key="test-master-key-phase31-strong-secret")
    assert mask_secret(raw_secret) == "ghp_***cdef"

    put_r = client.put(f"/api/v1/tenants/{tid}/secrets", json={"provider": "github", "secret_value": raw_secret}, headers=_hdr("u_owner"))
    assert put_r.status_code == 200 and raw_secret not in put_r.text
    assert put_r.json()["masked_preview"] == "ghp_***cdef" and put_r.json()["key_version"] == 1

    with session_factory() as s:
        db_row = s.scalar(select(TenantSecretModel).where(TenantSecretModel.tenant_id == tid, TenantSecretModel.provider == "github"))
        assert db_row is not None and raw_secret not in db_row.ciphertext
        original_ct = db_row.ciphertext

    list_r = client.get(f"/api/v1/tenants/{tid}/secrets", headers=_hdr("u_owner"))
    assert list_r.status_code == 200 and raw_secret not in list_r.text and list_r.json()["count"] == 1

    rot_blocked = client.post(
        f"/api/v1/tenants/{tid}/secrets/github/rotate",
        json={"new_secret_value": new_secret, "hitl_approved": False}, headers=_hdr("u_owner"),
    )
    assert rot_blocked.status_code == 409 and "HITL_APPROVAL_REQUIRED" in rot_blocked.text
    assert "saas_secret_rotate" in rot_blocked.text
    with session_factory() as s:
        unchanged = s.scalar(select(TenantSecretModel).where(TenantSecretModel.tenant_id == tid, TenantSecretModel.provider == "github"))
        assert unchanged.ciphertext == original_ct

    rot_ok = client.post(
        f"/api/v1/tenants/{tid}/secrets/github/rotate",
        json={"new_secret_value": new_secret, "hitl_approved": True, "approval_id": "apr_1"}, headers=_hdr("u_owner"),
    )
    assert rot_ok.status_code == 200 and rot_ok.json()["key_version"] == 2
    assert new_secret not in rot_ok.text and raw_secret not in rot_ok.text
    rot_events = [p for t, p in events if t == TOPIC_SAAS_SECRET_ROTATED]
    assert rot_events and new_secret not in str(rot_events) and raw_secret not in str(rot_events)

    assert client.delete(f"/api/v1/tenants/{tid}/secrets/github", headers=_hdr("u_owner")).status_code == 409
    assert client.delete(f"/api/v1/tenants/{tid}/secrets/github?hitl_approved=true", headers=_hdr("u_owner")).status_code == 200


def test_mcp_tools_72_73_policies_and_gateway_guard(auth_env):
    session_factory, _ = auth_env
    assert len(TOOL_REGISTRY) == 74
    assert "saas_tenant_provision" in TOOL_REGISTRY and "saas_vault_manage" in TOOL_REGISTRY

    policies = yaml.safe_load(Path("services/hitl_service/policies.yaml").read_text(encoding="utf-8"))
    pol = policies["actions"]["saas_secret_rotate"]
    assert pol["risk_level"] == "HIGH" and pol["allow_auto_approve"] is False and pol["ttl_seconds"] == 900

    assert check_tool_role_permission("viewer", "saas_vault_manage", {"action": "list_secrets_metadata"}) is True
    assert check_tool_role_permission("viewer", "saas_vault_manage", {"action": "propose_secret_rotate"}) is False

    prov = saas_tenant_provision(
        action="provision_workspace", name="Gamma", slug="gamma-ops",
        role="developer", session_factory=session_factory,
    )
    assert prov["ok"] is True and prov["plan_tier"] == "free"

    lst = saas_vault_manage(action="list_secrets_metadata", tenant_id="t_gamma_ops", role="viewer", session_factory=session_factory)
    assert lst["ok"] is True and lst["read_only"] is True and lst["secrets"] == []

    prop = saas_vault_manage(
        action="propose_secret_rotate", tenant_id="t_gamma_ops", provider="github",
        role="developer", session_factory=session_factory,
    )
    assert prop["ok"] is True and prop["hitl_required"] is True and prop["executed"] is False
    assert prop["allow_auto_approve"] is False and prop["approval_action"] == "saas_secret_rotate"

    bad1 = saas_tenant_provision(action="drop_all_tenants", role="admin", session_factory=session_factory)
    bad2 = saas_vault_manage(action="export_plaintext", role="admin", session_factory=session_factory)
    assert bad1["error_code"] == "INVALID_ACTION" and bad1["status_code"] == 400
    assert bad2["error_code"] == "INVALID_ACTION" and bad2["status_code"] == 400

    gw_client = TestClient(gw_main.app)
    assert gw_client.get("/api/v1/tenants/t_gamma_ops").status_code == 401
    viewer_tok = create_jwt_token("v1", gw_main.settings.jwt_secret_key, algorithm=gw_main.settings.jwt_algorithm, role="viewer", tenant_id="t_gamma_ops")
    assert gw_client.post("/api/v1/tenants", json={"name": "Nope", "slug": "nope-ws"}, headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 403


def test_hitl_saas_secret_rotate_handler_registered_and_zero_plaintext(caplog: pytest.LogCaptureFixture):
    from services.hitl_service.handlers import (
        ACTION_HANDLERS,
        WRITE_HANDLERS,
        build_dry_run_preview,
    )

    assert "saas_secret_rotate" in WRITE_HANDLERS and "saas_secret_rotate" in ACTION_HANDLERS
    raw_secret = "ghp_SUPERSECRET9876543210"
    payload = {"tenant_id": "t_acme_ops", "provider": "github", "operation": "rotate", "new_secret_value": raw_secret}

    preview = build_dry_run_preview("saas_secret_rotate", payload)
    assert preview["kind"] == "phase31_saas_vault" and raw_secret not in str(preview)

    with caplog.at_level("INFO"):
        res = WRITE_HANDLERS["saas_secret_rotate"](payload)
    assert res["status"] == "executed" and res["action_type"] == "saas_secret_rotate"
    assert res["tenant_id"] == "t_acme_ops" and res["provider"] == "github" and res["operation"] == "rotate"
    assert res["hitl_approved"] is True and datetime.fromisoformat(res["approved_at"]).tzinfo is not None
    assert "t_acme_ops" in res["summary"] and raw_secret not in str(res) and raw_secret not in caplog.text

"""Unit tests for Phase 31 Telegram `/tenant` and `/vault` commands."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.auth_service.db import AuthBase
from services.auth_service.tenant_models import TenantSecretModel
from services.auth_service.vault_crypto import encrypt_secret, mask_secret, secret_fingerprint
from services.notification_service.services import command_router
from services.notification_service.services.tenant_commands import (
    TENANT_HELP_LINE,
    handle_tenant_command,
    handle_vault_command,
)


@pytest.fixture()
def tenant_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'tg_p31.db'}", connect_args={"check_same_thread": False})
    AuthBase.metadata.create_all(bind=engine)
    monkeypatch.setenv("SAAS_VAULT_MASTER_KEY", "tg-test-master-key-phase31")
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _capture_sender():
    sent: list[tuple[str, str, Any]] = []

    async def send(chat_id: str, text: str, **kwargs: Any) -> None:
        sent.append((chat_id, text, kwargs.get("reply_markup")))

    return sent, send


@pytest.mark.asyncio
async def test_tenant_create_info_invite_and_rbac(tenant_db):
    sent, send = _capture_sender()

    denied = await handle_tenant_command("c1", "create acme-tg Acme TG", user_role="viewer", send_fn=send, session_factory=tenant_db)
    assert denied["ok"] is False and denied["status_code"] == 403

    created = await handle_tenant_command("c1", "create acme-tg Acme TG", user_role="developer", send_fn=send, session_factory=tenant_db)
    assert created["ok"] is True and created["result"]["tenant_id"] == "t_acme_tg"

    info = await handle_tenant_command("c1", "info t_acme_tg", user_role="viewer", send_fn=send, session_factory=tenant_db)
    assert info["ok"] is True and info["read_only"] is True and "t_acme_tg" in sent[-1][1]

    inv_denied = await handle_tenant_command("c1", "invite t_acme_tg dev@acme.io", user_role="viewer", send_fn=send, session_factory=tenant_db)
    assert inv_denied["ok"] is False and inv_denied["status_code"] == 403

    inv_ok = await handle_tenant_command("c1", "invite t_acme_tg dev@acme.io admin", user_role="admin", send_fn=send, session_factory=tenant_db)
    assert inv_ok["ok"] is True and inv_ok["result"]["invite_role"] == "admin" and inv_ok["result"]["ttl_hours"] == 72


@pytest.mark.asyncio
async def test_vault_list_zero_plaintext_and_rotate_hitl_card(tenant_db):
    sent, send = _capture_sender()
    raw_secret = "ghp_1234567890abcdef"
    with tenant_db() as s:
        s.add(TenantSecretModel(
            secret_id="sec_1", tenant_id="t_acme_tg", provider="github",
            ciphertext=encrypt_secret("t_acme_tg", raw_secret),
            masked_preview=mask_secret(raw_secret),
            fingerprint_sha256=secret_fingerprint(raw_secret),
            key_version=2,
        ))
        s.commit()

    lst = await handle_vault_command("c1", "list t_acme_tg", user_role="viewer", send_fn=send, session_factory=tenant_db)
    assert lst["ok"] is True and lst["read_only"] is True
    assert "ghp_***cdef" in sent[-1][1] and raw_secret not in sent[-1][1]

    blocked_secret = await handle_vault_command(
        "c1", f"rotate t_acme_tg github {raw_secret}", user_role="admin", send_fn=send, session_factory=tenant_db
    )
    assert blocked_secret["ok"] is False and blocked_secret["error"] == "plaintext_secret_blocked"
    assert raw_secret not in sent[-1][1]

    denied = await handle_vault_command("c1", "rotate t_acme_tg github", user_role="viewer", send_fn=send, session_factory=tenant_db)
    assert denied["ok"] is False and denied["status_code"] == 403

    rot = await handle_vault_command(
        "c1", "rotate t_acme_tg github", user_role="developer", requested_by="idan",
        send_fn=send, session_factory=tenant_db,
    )
    assert rot["ok"] is True and rot["mode"] == "dry_run" and rot["requires_hitl"] is True
    assert rot["approval_action"] == "saas_secret_rotate" and rot["risk_level"] == "HIGH"
    assert rot["allow_auto_approve"] is False
    kb = sent[-1][2]
    assert kb and kb["inline_keyboard"][0][0]["callback_data"].startswith("approve:")
    assert kb["inline_keyboard"][0][1]["callback_data"].startswith("reject:")


@pytest.mark.asyncio
async def test_vault_rotate_hitl_enqueued_uses_default_tenant_and_no_duplicate_card(tenant_db, monkeypatch: pytest.MonkeyPatch):
    import services.notification_service.services.tenant_commands as tc

    sent, send = _capture_sender()
    captured: dict[str, Any] = {}

    class _FakeResp:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, Any]:
            return {"action_id": "act_hitl_123"}

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            pass

        async def post(self, url: str, json: dict[str, Any], headers: dict[str, str]) -> _FakeResp:
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return _FakeResp()

    monkeypatch.setattr(tc.httpx, "AsyncClient", _FakeClient)

    rot = await handle_vault_command(
        "c1", "rotate t_acme_ops github", user_role="developer", requested_by="idan",
        send_fn=send, session_factory=tenant_db, hitl_service_url="http://hitl-service:8002",
    )
    assert captured["url"] == "http://hitl-service:8002/api/v1/hitl/enqueue"
    assert captured["headers"] == {"X-Tenant-ID": "default"}
    assert captured["json"]["tenant_id"] == "default"
    assert captured["json"]["payload"] == {
        "tenant_id": "t_acme_ops", "provider": "github", "operation": "rotate", "requested_by": "idan",
    }
    assert rot["ok"] is True and rot["mode"] == "hitl_enqueued" and rot["action_id"] == "act_hitl_123"
    assert rot["requires_hitl"] is True and rot["reply_markup"] is None
    assert len(sent) == 1 and sent[0][2] is None and "act_hitl_123" in sent[0][1] and "t_acme_ops" in sent[0][1]


@pytest.mark.asyncio
async def test_command_router_wires_tenant_vault_and_help(monkeypatch: pytest.MonkeyPatch):
    sent, send = _capture_sender()
    called: list[tuple[str, str]] = []

    async def fake_tenant(chat_id: str, args: str, **kwargs: Any) -> dict[str, Any]:
        called.append(("tenant", args))
        return {"ok": True, "source": "telegram", "type": "tenant_info"}

    async def fake_vault(chat_id: str, args: str, **kwargs: Any) -> dict[str, Any]:
        called.append(("vault", args))
        return {"ok": True, "source": "telegram", "type": "vault_list"}

    monkeypatch.setattr(command_router.tenant_commands, "handle_tenant_command", fake_tenant)
    monkeypatch.setattr(command_router.tenant_commands, "handle_vault_command", fake_vault)

    await command_router._dispatch_slash_command("c1", "/help", send)
    assert TENANT_HELP_LINE in sent[-1][1]

    await command_router._dispatch_slash_command("c1", "/tenant info t_acme", send, user_role="viewer")
    await command_router._dispatch_slash_command("c1", "/vault list t_acme", send, user_role="viewer")
    assert called == [("tenant", "info t_acme"), ("vault", "list t_acme")]


@pytest.mark.asyncio
async def test_router_passes_hitl_url_and_owner_role_resolution(monkeypatch: pytest.MonkeyPatch):
    sent, send = _capture_sender()
    captured: dict[str, Any] = {}

    async def fake_vault(chat_id: str, args: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"ok": True, "source": "telegram", "type": "vault_rotate"}

    monkeypatch.setattr(command_router.tenant_commands, "handle_vault_command", fake_vault)
    monkeypatch.setattr(command_router, "_telegram_send_safe", send)
    monkeypatch.setattr(command_router.settings, "telegram_chat_id", "999001")
    monkeypatch.setattr(command_router.settings, "hitl_service_url", "http://hitl-service:8002")

    # Real Telegram message (no role field) from owner chat_id -> admin + hitl_service_url forwarded
    await command_router._process_telegram_message({"chat": {"id": 999001}, "from": {"id": 999001}, "text": "/vault rotate t_acme github"})
    assert captured["user_role"] == "admin" and captured["hitl_service_url"] == "http://hitl-service:8002"

    # Explicit role="viewer" stays viewer (RBAC preserved)
    captured.clear()
    await command_router._process_telegram_message({"chat": {"id": 999001}, "from": {"id": 999001, "role": "viewer"}, "text": "/vault rotate t_acme github"})
    assert captured["user_role"] == "viewer" and captured["hitl_service_url"] == "http://hitl-service:8002"


@pytest.mark.asyncio
async def test_tenant_command_reports_internal_exception_instead_of_silence():
    sent, send = _capture_sender()

    def boom():
        raise RuntimeError("db unavailable")

    res = await handle_tenant_command("c1", "create fail-ws Fail", user_role="admin", send_fn=send, session_factory=boom)
    assert res["ok"] is False and res["status_code"] == 500 and "RuntimeError" in sent[-1][1]

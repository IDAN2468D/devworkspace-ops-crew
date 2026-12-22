"""Tests for expanded Windows PC app catalog and Telegram Android /phone launcher."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from services.local_pc_bridge.app_catalog import DEFAULT_ALLOWED_APPS, resolve_app_executable
from services.local_pc_bridge.config import DEFAULT_ALLOWED_APPS as REEXPORTED_APPS
from services.local_pc_bridge.executors import launch_app
from services.notification_service.services import command_router, phone_commands
from services.notification_service.services.phone_bridge import (
    DEFAULT_ANDROID_APPS,
    InMemoryPhoneBridgeClient,
    PhoneBridgeClient,
    parse_allowed_android_apps,
)
from shared.schemas_phase18 import PCAppLaunchRequest

EXPECTED_WINDOWS_APPS = {
    "vscode", "chrome", "antigravity", "spotify", "terminal", "notepad", "postman",
    "docker", "cursor", "edge", "explorer", "calc", "whatsapp", "telegram", "discord", "teams",
}


def test_windows_catalog_has_all_16_apps_and_reexports() -> None:
    assert set(DEFAULT_ALLOWED_APPS.keys()) == EXPECTED_WINDOWS_APPS
    assert REEXPORTED_APPS == DEFAULT_ALLOWED_APPS


def test_launch_newly_allowlisted_windows_app_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_postman = tmp_path / "Postman" / "Postman.exe"
    fake_postman.parent.mkdir(parents=True)
    fake_postman.write_bytes(b"exe")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    assert resolve_app_executable("postman", "postman") == str(fake_postman)
    res = launch_app(PCAppLaunchRequest(app_name="postman", dry_run=True), DEFAULT_ALLOWED_APPS)
    assert res.status == "dry_run"
    assert res.dry_run_preview and str(fake_postman) in res.dry_run_preview


def test_resolve_discord_versioned_executable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    v1 = tmp_path / "Discord" / "app-1.0.9150" / "Discord.exe"
    v2 = tmp_path / "Discord" / "app-1.0.9160" / "Discord.exe"
    v1.parent.mkdir(parents=True)
    v2.parent.mkdir(parents=True)
    v1.write_bytes(b"1")
    v2.write_bytes(b"2")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert resolve_app_executable("discord", "discord") == str(v2)


def test_launch_rejects_non_allowlisted_windows_app() -> None:
    with pytest.raises(PermissionError, match="cmd"):
        launch_app(PCAppLaunchRequest(app_name="cmd", dry_run=True), DEFAULT_ALLOWED_APPS)


def test_parse_allowed_android_apps_filters_unknown() -> None:
    parsed = parse_allowed_android_apps("waze, bank_app, spotify")
    assert list(parsed.keys()) == ["waze", "spotify"]
    assert all(url.startswith("https://") for url in parsed.values())


@pytest.mark.asyncio
async def test_phone_open_rejects_non_admin_viewer(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, str, Any]] = []
    client = InMemoryPhoneBridgeClient()
    monkeypatch.setattr(phone_commands.settings, "telegram_allowed_user_ids", "")
    async def fake_send(chat_id: str, text: str, reply_markup: Any = None) -> None:
        sent.append((chat_id, text, reply_markup))
    res = await phone_commands.handle_phone_command("123", "open waze", user_role="viewer", bridge_client=client, send_fn=fake_send)
    assert res["ok"] is False and res["status_code"] == 403
    assert client.launched_apps == [] and sent and "admin" in sent[0][1]

@pytest.mark.asyncio
async def test_phone_apps_lists_allowlist_without_webhook(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    client = InMemoryPhoneBridgeClient()
    monkeypatch.setattr(phone_commands.settings, "phone_bridge_webhook_url", "")
    async def fake_send(chat_id: str, text: str, reply_markup: Any = None) -> None:
        sent.append(text)
    res = await phone_commands.handle_phone_command("123", "apps", user_role="admin", bridge_client=client, send_fn=fake_send)
    assert res["ok"] is True and set(res["apps"]) == set(DEFAULT_ANDROID_APPS.keys())
    assert client.launched_apps == [] and "waze" in sent[0]


@pytest.mark.asyncio
async def test_phone_open_launches_via_webhook_client(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    captured: dict[str, Any] = {}
    url = "https://trigger.macrodroid.com/device123/launch_app"
    monkeypatch.setattr(phone_commands.settings, "phone_bridge_webhook_url", url)
    monkeypatch.setattr(phone_commands.settings, "phone_bridge_token", "super-secret-token")

    class FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured["timeout"] = kwargs.get("timeout")

        async def __aenter__(self) -> FakeAsyncClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, target: str, params: Any = None, json: Any = None, headers: Any = None) -> Any:
            captured.update({"url": target, "params": params, "json": json, "headers": headers})
            return httpx.Response(200, request=httpx.Request("POST", target))

    monkeypatch.setattr("services.notification_service.services.phone_bridge.httpx.AsyncClient", FakeAsyncClient)

    async def fake_send(chat_id: str, text: str, reply_markup: Any = None) -> None:
        sent.append(text)

    res = await phone_commands.handle_phone_command("123", "open waze", user_role="admin", send_fn=fake_send)
    assert res["ok"] is True and res["mode"] == "webhook"
    assert captured["url"] == url and captured["params"] == {"app": "waze"}
    assert "token" not in captured["params"]
    assert captured["headers"] == {"X-Phone-Bridge-Token": "super-secret-token"}
    assert captured["timeout"] == 5.0 and "waze" in sent[0]


@pytest.mark.asyncio
async def test_phone_open_rejects_non_allowlisted_app() -> None:
    client = InMemoryPhoneBridgeClient()
    async def fake_send(chat_id: str, text: str, reply_markup: Any = None) -> None:
        return None
    res = await phone_commands.handle_phone_command("123", "open bank_app", user_role="admin", bridge_client=client, send_fn=fake_send)
    assert res["ok"] is False and res["status_code"] == 403 and res["error"] == "app_not_allowed"
    assert client.launched_apps == []

@pytest.mark.asyncio
async def test_phone_bridge_rejects_insecure_http_url(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="https://"):
        PhoneBridgeClient("http://trigger.macrodroid.com/device123/launch_app", token="tok")
    monkeypatch.setattr(phone_commands.settings, "phone_bridge_webhook_url", "http://trigger.macrodroid.com/id/launch_app")
    async def fake_send(chat_id: str, text: str, reply_markup: Any = None) -> None:
        return None
    res = await phone_commands.handle_phone_command("123", "open waze", user_role="admin", send_fn=fake_send)
    assert res["ok"] is False and res["status_code"] == 400 and res["error"] == "invalid_webhook_url"


@pytest.mark.asyncio
async def test_phone_open_webhook_error_redacts_token_and_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    sent_markups: list[Any] = []
    secret = "tok-leak-check"
    monkeypatch.setattr(phone_commands.settings, "phone_bridge_webhook_url", "https://trigger.macrodroid.com/id/launch_app")
    monkeypatch.setattr(phone_commands.settings, "phone_bridge_token", secret)

    class FailingAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None: ...
        async def __aenter__(self) -> FailingAsyncClient: return self
        async def __aexit__(self, *args: Any) -> None: return None
        async def post(self, *args: Any, **kwargs: Any) -> Any: raise httpx.ConnectError(f"failed {secret}")

    monkeypatch.setattr("services.notification_service.services.phone_bridge.httpx.AsyncClient", FailingAsyncClient)

    async def fake_send(chat_id: str, text: str, reply_markup: Any = None) -> None:
        sent_markups.append(reply_markup)

    res = await phone_commands.handle_phone_command("123", "open waze", user_role="admin", send_fn=fake_send)
    assert res["ok"] is False and res["status_code"] == 502
    assert secret not in res["result"]["detail"] and "[REDACTED]" in res["result"]["detail"]
    assert sent_markups[0]["inline_keyboard"][0][0]["url"] == DEFAULT_ANDROID_APPS["waze"]


@pytest.mark.asyncio
async def test_phone_open_deep_link_fallback_and_router(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, Any]] = []
    monkeypatch.setattr(phone_commands.settings, "phone_bridge_webhook_url", "")
    monkeypatch.setattr(command_router, "_is_authorized_telegram_chat", lambda chat_id: True)

    async def fake_send(chat_id: str, text: str, reply_markup: Any = None) -> None:
        sent.append((text, reply_markup))

    monkeypatch.setattr(command_router, "resolve_hook", lambda name, default: fake_send)
    msg = {"chat": {"id": "123"}, "from": {"id": 1, "username": "boss"}, "user_role": "admin", "text": "/phone open waze"}
    res = await command_router._process_telegram_message(msg)
    assert res["ok"] is True and res["mode"] == "deep_link_fallback"
    btn = sent[0][1]["inline_keyboard"][0][0]
    assert btn["url"] == DEFAULT_ANDROID_APPS["waze"] and btn["url"].startswith("https://")

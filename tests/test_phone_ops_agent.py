"""Unit tests for natural-language AndroidPhoneOpsAgent and routing."""

from __future__ import annotations

from typing import Any

import pytest

from services.ops_agent_service.agents_phone_ops import (
    DEFAULT_ANDROID_APPS,
    is_phone_ops_prompt,
    normalize_android_app,
    phone_launch_android_app,
    phone_list_allowed_apps,
)
from services.ops_agent_service.config import get_ops_settings


def test_phone_ops_prompt_detection_and_hebrew_aliases() -> None:
    assert is_phone_ops_prompt("תפתח לי ווייז בטלפון") is True
    assert is_phone_ops_prompt("open spotify on my phone") is True
    assert is_phone_ops_prompt("תפתח postman במחשב") is False
    assert normalize_android_app("ווייז") == "waze"
    assert normalize_android_app("יוטיוב") == "youtube"
    assert normalize_android_app("Spotify") == "spotify"


def test_phone_launch_deep_link_fallback_and_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONE_BRIDGE_WEBHOOK_URL", "")
    monkeypatch.setenv("PHONE_ALLOWED_APPS", "")
    get_ops_settings.cache_clear()

    listed = phone_list_allowed_apps()
    assert listed["ok"] is True and "waze" in listed["apps"]

    res = phone_launch_android_app("ווייז")
    assert res["ok"] is True
    assert res["mode"] == "deep_link_fallback"
    assert res["app"] == "waze"
    assert res["deep_link"] == DEFAULT_ANDROID_APPS["waze"]

    denied = phone_launch_android_app("bank_app")
    assert denied["ok"] is False and denied["error"] == "app_not_allowed"


def test_phone_launch_https_webhook_and_rejects_http(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _Resp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

    def _fake_post(url: str, *, params: dict[str, Any], json: dict[str, Any], headers: dict[str, str], timeout: float) -> _Resp:
        captured.update({"url": url, "params": params, "json": json, "headers": headers, "timeout": timeout})
        return _Resp()

    monkeypatch.setattr("services.ops_agent_service.agents_phone_ops.httpx.post", _fake_post)
    monkeypatch.setenv("PHONE_BRIDGE_WEBHOOK_URL", DEFAULT_ANDROID_APPS["waze"])
    monkeypatch.setenv("PHONE_BRIDGE_TOKEN", "secret-tok")
    get_ops_settings.cache_clear()

    res = phone_launch_android_app("יוטיוב")
    assert res == {"ok": True, "mode": "webhook", "app": "youtube", "status_code": 200}
    assert captured["params"] == {"app": "youtube"}
    assert captured["headers"] == {"X-Phone-Bridge-Token": "secret-tok"}

    insecure_url = DEFAULT_ANDROID_APPS["waze"].replace("https", "http", 1)
    monkeypatch.setenv("PHONE_BRIDGE_WEBHOOK_URL", insecure_url)
    get_ops_settings.cache_clear()
    with pytest.raises(ValueError, match="https"):
        phone_launch_android_app("waze")

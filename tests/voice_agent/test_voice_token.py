"""Tests for POST /api/v1/voice/token authentication and LiveKit JWT minting."""

from __future__ import annotations

import time
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.api_gateway.voice_token import (
    TOKEN_TTL_SECONDS,
    _UsedJtiStore,
    create_voice_token_router,
)

VOICE_SECRET = "super-secret-voice-access-key-test-123"
LK_API_KEY = "lk-test-api-key"
LK_API_SECRET = "lk-test-api-secret-value-long-enough-32bytes"
LK_PUBLIC_URL = "wss://livekit.example.com"


def _make_launch_token(
    *,
    sub: str = "1001",
    secret: str = VOICE_SECRET,
    purpose: str = "voice_launch",
    ttl_seconds: int = 120,
    jti: str | None = None,
) -> str:
    now = int(time.time())
    payload = {
        "sub": sub,
        "chat_id": sub,
        "jti": jti or uuid4().hex,
        "iat": now,
        "exp": now + ttl_seconds,
        "purpose": purpose,
    }
    token = jwt.encode(payload, secret, algorithm="HS256")
    return token.decode("utf-8") if isinstance(token, bytes) else token


@pytest.fixture()
def voice_client() -> TestClient:
    settings = SimpleNamespace(
        voice_access_secret=VOICE_SECRET,
        telegram_allowed_user_ids="1001,2002",
        livekit_api_key=LK_API_KEY,
        livekit_api_secret=LK_API_SECRET,
        livekit_public_url=LK_PUBLIC_URL,
    )
    app = FastAPI()
    app.include_router(create_voice_token_router(settings, jti_store=_UsedJtiStore()))
    return TestClient(app)


def _assert_valid_livekit_response(resp_json: dict[str, str], raw_text: str) -> dict[str, object]:
    assert set(resp_json.keys()) == {"token", "room_name", "livekit_url"}
    assert resp_json["room_name"].startswith("ops-voice-")
    assert resp_json["livekit_url"] == LK_PUBLIC_URL
    assert VOICE_SECRET not in raw_text
    assert LK_API_SECRET not in raw_text

    claims = jwt.decode(
        resp_json["token"],
        LK_API_SECRET,
        algorithms=["HS256"],
        options={"verify_aud": False},
    )
    assert claims["iss"] == LK_API_KEY
    video = claims["video"]
    assert video["roomJoin"] is True
    assert video["room"] == resp_json["room_name"]

    now = time.time()
    remaining = claims["exp"] - now
    assert TOKEN_TTL_SECONDS - 60 <= remaining <= TOKEN_TTL_SECONDS + 30
    return claims


def test_voice_token_rejects_missing_auth(voice_client: TestClient) -> None:
    resp = voice_client.post("/api/v1/voice/token", json={})
    assert resp.status_code == 401


def test_voice_token_rejects_invalid_access_key(voice_client: TestClient) -> None:
    resp = voice_client.post(
        "/api/v1/voice/token",
        headers={"X-Voice-Access-Key": "wrong-key"},
        json={},
    )
    assert resp.status_code == 401


def test_voice_token_rejects_invalid_signature_and_wrong_purpose(voice_client: TestClient) -> None:
    bad_sig = _make_launch_token(secret="other-secret-key-at-least-32-bytes-long")
    assert voice_client.post("/api/v1/voice/token", json={"launch_token": bad_sig}).status_code == 401

    wrong_purpose = _make_launch_token(purpose="other_purpose")
    assert voice_client.post("/api/v1/voice/token", json={"launch_token": wrong_purpose}).status_code == 401


def test_voice_token_rejects_expired_launch_token(voice_client: TestClient) -> None:
    expired = _make_launch_token(ttl_seconds=-30)
    resp = voice_client.post("/api/v1/voice/token", json={"launch_token": expired})
    assert resp.status_code == 401


def test_voice_token_rejects_unauthorized_telegram_user_id(voice_client: TestClient) -> None:
    unauth = _make_launch_token(sub="9999")
    resp = voice_client.post("/api/v1/voice/token", json={"launch_token": unauth})
    assert resp.status_code == 401


def test_voice_token_valid_launch_token_and_replay_blocked(voice_client: TestClient) -> None:
    launch_token = _make_launch_token(sub="1001", jti="single-use-jti-1")

    first = voice_client.post("/api/v1/voice/token", json={"launch_token": launch_token})
    assert first.status_code == 200
    claims = _assert_valid_livekit_response(first.json(), first.text)
    assert claims["sub"] == "tg-1001"

    replay = voice_client.post("/api/v1/voice/token", json={"launch_token": launch_token})
    assert replay.status_code == 401


def test_voice_token_valid_access_key_header(voice_client: TestClient) -> None:
    resp = voice_client.post(
        "/api/v1/voice/token",
        headers={"X-Voice-Access-Key": VOICE_SECRET},
        json={"participant_name": "CarDriver"},
    )
    assert resp.status_code == 200
    claims = _assert_valid_livekit_response(resp.json(), resp.text)
    assert str(claims["sub"]).startswith("voice-user-")
    assert claims["name"] == "CarDriver"

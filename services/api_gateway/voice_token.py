"""LiveKit Voice WebRTC auth & short-lived room token minting for API Gateway."""

from __future__ import annotations

import hashlib
import hmac
import time
from datetime import timedelta
from typing import Any
from uuid import uuid4

import jwt
from fastapi import APIRouter, Body, Header, HTTPException, status
from pydantic import BaseModel

TOKEN_TTL_SECONDS = 900  # 15 minutes


class VoiceTokenRequest(BaseModel):
    launch_token: str | None = None
    participant_name: str | None = None
    telegram_chat_id: str | None = None


class _UsedJtiStore:
    """In-memory TTL store preventing launch_token replay attacks."""

    def __init__(self) -> None:
        self._entries: dict[str, float] = {}

    def consume(self, jti: str, exp_ts: float) -> bool:
        """Return True if jti is fresh and now marked used; False on replay."""
        now = time.time()
        self._entries = {k: exp for k, exp in self._entries.items() if exp > now}
        if jti in self._entries:
            return False
        self._entries[jti] = max(exp_ts, now + 60.0)
        return True

    def clear(self) -> None:
        self._entries.clear()


_used_jti_store = _UsedJtiStore()


def _parse_allowed_user_ids(raw: str) -> set[str]:
    return {item.strip() for item in (raw or "").split(",") if item.strip()}


def _verify_launch_token(
    launch_token: str,
    secret: str,
    allowed_ids_raw: str,
    jti_store: _UsedJtiStore,
    *,
    single_use: bool = True,
) -> str:
    try:
        claims = jwt.decode(launch_token, secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid launch_token: {exc}") from exc

    if claims.get("purpose") != "voice_launch":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid launch_token purpose")

    sub = str(claims.get("sub") or "").strip()
    allowed_ids = _parse_allowed_user_ids(allowed_ids_raw)
    if not sub or not allowed_ids or sub not in allowed_ids:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized telegram_user_id")

    jti = str(claims.get("jti") or "").strip() or hashlib.sha256(launch_token.encode("utf-8")).hexdigest()
    exp_ts = float(claims.get("exp", time.time() + 300))
    if single_use and not jti_store.consume(jti, exp_ts):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="launch_token has already been used")
    return f"tg-{sub}"


def _mint_livekit_token(
    *, api_key: str, api_secret: str, room_name: str, identity: str, participant_name: str
) -> str:
    try:
        from livekit import api as lk_api  # type: ignore[import-not-found]

        return (
            lk_api.AccessToken(api_key, api_secret)
            .with_identity(identity)
            .with_name(participant_name)
            .with_ttl(timedelta(seconds=TOKEN_TTL_SECONDS))
            .with_grants(
                lk_api.VideoGrants(
                    room_join=True, room=room_name, can_publish=True, can_subscribe=True, can_publish_data=True
                )
            )
            .to_jwt()
        )
    except ImportError:
        now = int(time.time())
        payload = {
            "iss": api_key,
            "sub": identity,
            "name": participant_name,
            "nbf": now,
            "exp": now + TOKEN_TTL_SECONDS,
            "jti": identity,
            "video": {
                "roomJoin": True,
                "room": room_name,
                "canPublish": True,
                "canSubscribe": True,
                "canPublishData": True,
            },
        }
        token = jwt.encode(payload, api_secret, algorithm="HS256")
        return token if isinstance(token, str) else token.decode("utf-8")


def create_voice_token_router(settings: Any, jti_store: _UsedJtiStore | None = None) -> APIRouter:
    """Create API Gateway router exposing POST /api/v1/voice/token."""
    router = APIRouter(tags=["Voice"])
    store = jti_store or _used_jti_store

    @router.post("/api/v1/voice/token")
    async def issue_voice_token(
        body: VoiceTokenRequest | None = Body(default=None),
        x_voice_access_key: str | None = Header(default=None, alias="X-Voice-Access-Key"),
    ) -> dict[str, str]:
        voice_secret = str(getattr(settings, "voice_access_secret", "") or "").strip()
        if not voice_secret:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Voice auth not configured")

        if x_voice_access_key is not None and x_voice_access_key != "":
            if not hmac.compare_digest(x_voice_access_key, voice_secret):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid X-Voice-Access-Key")
            identity = f"voice-user-{uuid4().hex[:8]}"
        elif body is not None and body.launch_token:
            allowed_raw = str(getattr(settings, "telegram_allowed_user_ids", "") or "")
            single_use = bool(getattr(settings, "voice_launch_token_single_use", True))
            identity = _verify_launch_token(
                body.launch_token, voice_secret, allowed_raw, store, single_use=single_use
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing X-Voice-Access-Key header or launch_token",
            )

        api_key = str(getattr(settings, "livekit_api_key", "") or "").strip()
        api_secret = str(getattr(settings, "livekit_api_secret", "") or "").strip()
        if not api_key or not api_secret:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="LiveKit not configured")

        room_name = f"ops-voice-{uuid4().hex[:12]}"
        participant_name = (body.participant_name if body and body.participant_name else identity).strip()
        token = _mint_livekit_token(
            api_key=api_key,
            api_secret=api_secret,
            room_name=room_name,
            identity=identity,
            participant_name=participant_name,
        )
        livekit_public_url = str(getattr(settings, "livekit_public_url", "ws://localhost:7880") or "").strip()
        return {"token": token, "room_name": room_name, "livekit_url": livekit_public_url}

    return router

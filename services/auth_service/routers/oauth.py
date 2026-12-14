"""Google OAuth 2.0 login and callback endpoints."""

from __future__ import annotations

import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select

from services.auth_service.db import UserModel
from services.auth_service.routers.tokens import GOOGLE_OAUTH_SCOPES, GOOGLE_TOKEN_URL
from shared.events import TOPIC_AUTH_USER_AUTHENTICATED
from shared.schemas import AuthTokenResponse

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
_oauth_states: set[str] = set()

router = APIRouter()


async def _exchange_google_code(code: str) -> tuple[dict[str, Any], dict[str, Any]]:
    from services.auth_service import main as auth_main

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": auth_main.settings.google_client_id,
                "client_secret": auth_main.settings.google_client_secret,
                "redirect_uri": auth_main.settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if token_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Google token exchange failed: {token_resp.text}",
            )
        token_data = token_resp.json()
        userinfo_resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {token_data['access_token']}"},
        )
        if userinfo_resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to fetch Google user profile",
            )
        return token_data, userinfo_resp.json()


@router.get("/api/v1/auth/google/login")
def google_login() -> dict[str, str]:
    from services.auth_service import main as auth_main

    if not auth_main.settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="GOOGLE_CLIENT_ID is not configured",
        )
    state = secrets.token_urlsafe(24)
    if len(_oauth_states) >= 1000:
        _oauth_states.clear()
    _oauth_states.add(state)
    params = {
        "client_id": auth_main.settings.google_client_id,
        "redirect_uri": auth_main.settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_OAUTH_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return {"auth_url": f"{GOOGLE_AUTH_URL}?{urlencode(params)}", "state": state}


@router.get("/api/v1/auth/google/callback", response_model=AuthTokenResponse)
async def google_callback(
    response: Response,
    code: str = Query(...),
    state: str = Query(...),
) -> AuthTokenResponse:
    from services.auth_service import main as auth_main

    if state not in _oauth_states:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state parameter",
        )
    _oauth_states.discard(state)

    token_data, userinfo = await auth_main._exchange_google_code(code)
    google_sub = str(userinfo["sub"])
    email = str(userinfo["email"])
    name = str(userinfo.get("name") or email.split("@")[0])
    picture_url = userinfo.get("picture")
    expires_at = datetime.now(UTC) + timedelta(seconds=int(token_data.get("expires_in", 3600)))

    is_new_user = False
    with auth_main.get_auth_session() as session:
        user = session.scalar(select(UserModel).where(UserModel.google_sub == google_sub))
        if user is None:
            is_new_user = True
            user = UserModel(
                user_id=str(uuid4()),
                google_sub=google_sub,
                email=email,
                name=name,
                picture_url=picture_url,
                google_access_token=token_data.get("access_token"),
                google_refresh_token=token_data.get("refresh_token"),
                google_scopes=token_data.get("scope", " ".join(GOOGLE_OAUTH_SCOPES)),
                token_expires_at=expires_at,
            )
            session.add(user)
        else:
            user.name = name
            user.picture_url = picture_url
            user.google_access_token = token_data.get("access_token")
            if token_data.get("refresh_token"):
                user.google_refresh_token = token_data["refresh_token"]
            user.google_scopes = token_data.get("scope", user.google_scopes)
            user.token_expires_at = expires_at
            user.updated_at = datetime.now(UTC)

        session.commit()
        session.refresh(user)
        auth_main._save_google_mcp_token_file(
            token_data, existing_refresh_token=user.google_refresh_token, user_id=user.user_id
        )
        jwt_token = auth_main._create_jwt(user)
        profile = auth_main._to_user_profile(user)

    await auth_main.event_bus.publish(
        topic=TOPIC_AUTH_USER_AUTHENTICATED,
        event_type="auth.user.authenticated",
        key=profile.user_id,
        payload={"user_id": profile.user_id, "email": profile.email, "is_new_user": is_new_user},
    )

    response.set_cookie(
        key="ops_session",
        value=jwt_token,
        httponly=True,
        secure=os.getenv("COOKIE_SECURE", "false").strip().lower() == "true",
        samesite="lax",
        max_age=auth_main.settings.jwt_expire_minutes * 60,
    )
    return AuthTokenResponse(
        access_token=jwt_token,
        is_new_user=is_new_user,
        user=profile,
        google_mcp_token_saved=True,
    )

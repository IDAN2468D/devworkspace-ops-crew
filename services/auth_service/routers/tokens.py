"""JWT, Google MCP token file persistence, and token refresh/logout endpoints."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from services.auth_service.db import UserModel
from shared.auth_utils import (
    DEFAULT_ROLE,
    DEFAULT_TENANT_ID,
    create_jwt_token,
    decode_jwt_token,
)
from shared.schemas import GoogleTokenRefreshResponse, UserProfile

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_OAUTH_SCOPES = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]

bearer_scheme = HTTPBearer(auto_error=False)
router = APIRouter()


def _create_jwt(
    user: UserModel,
    *,
    role: str | None = None,
    tenant_id: str | None = None,
) -> str:
    from services.auth_service import main as auth_main

    resolved_role = role or getattr(user, "role", None) or DEFAULT_ROLE
    resolved_tenant = tenant_id or getattr(user, "tenant_id", None) or DEFAULT_TENANT_ID
    return create_jwt_token(
        sub=user.user_id,
        secret_key=auth_main.settings.jwt_secret_key,
        algorithm=auth_main.settings.jwt_algorithm,
        expire_minutes=auth_main.settings.jwt_expire_minutes,
        role=resolved_role,
        tenant_id=resolved_tenant,
        extra_claims={"google_sub": user.google_sub, "email": user.email},
    )


def _save_google_mcp_token_file(
    token_data: dict[str, Any],
    existing_refresh_token: str | None = None,
    user_id: str | None = None,
) -> Path:
    from services.auth_service import main as auth_main

    token_path = Path(auth_main.settings.google_user_token_path)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    mcp_payload = {
        "type": "authorized_user",
        "client_id": auth_main.settings.google_client_id,
        "client_secret": auth_main.settings.google_client_secret,
        "access_token": token_data.get("access_token"),
        "refresh_token": token_data.get("refresh_token") or existing_refresh_token,
        "token_uri": GOOGLE_TOKEN_URL,
        "scopes": token_data.get("scope", " ".join(GOOGLE_OAUTH_SCOPES)).split(),
    }
    serialized = json.dumps(mcp_payload, indent=2)
    token_path.write_text(serialized, encoding="utf-8")
    if user_id:
        per_user_path = token_path.with_name(f"{token_path.stem}_{user_id}{token_path.suffix}")
        per_user_path.write_text(serialized, encoding="utf-8")
        return per_user_path
    return token_path


async def _refresh_google_access_token(refresh_token: str) -> dict[str, Any]:
    from services.auth_service import main as auth_main

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": auth_main.settings.google_client_id,
                "client_secret": auth_main.settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Google token refresh failed: {resp.text}",
            )
        return resp.json()


def _to_user_profile(user: UserModel) -> UserProfile:
    return UserProfile(
        user_id=user.user_id,
        google_sub=user.google_sub,
        email=user.email,
        name=user.name,
        picture_url=user.picture_url,
        google_mcp_connected=bool(user.google_access_token or user.google_refresh_token),
        created_at=user.created_at,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    ops_session: str | None = Cookie(default=None),
) -> UserProfile:
    from services.auth_service import main as auth_main

    raw_token = credentials.credentials if credentials and credentials.credentials else ops_session
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token or ops_session cookie.",
        )
    decoded = decode_jwt_token(
        raw_token, auth_main.settings.jwt_secret_key, auth_main.settings.jwt_algorithm
    )
    user_id = decoded.get("sub")
    with auth_main.get_auth_session() as session:
        user = session.get(UserModel, user_id)
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
        return _to_user_profile(user)


@router.get("/api/v1/auth/me", response_model=UserProfile)
def get_me(current_user: UserProfile = Depends(get_current_user)) -> UserProfile:
    return current_user


@router.post("/api/v1/auth/google/refresh", response_model=GoogleTokenRefreshResponse)
async def refresh_google_token(
    current_user: UserProfile = Depends(get_current_user),
) -> GoogleTokenRefreshResponse:
    from services.auth_service import main as auth_main

    with auth_main.get_auth_session() as session:
        user = session.get(UserModel, current_user.user_id)
        if not user or not user.google_refresh_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No Google refresh_token stored for this user. Re-authenticate via /api/v1/auth/google/login.",
            )
        token_data = await auth_main._refresh_google_access_token(user.google_refresh_token)
        expires_at = datetime.now(UTC) + timedelta(seconds=int(token_data.get("expires_in", 3600)))
        user.google_access_token = token_data.get("access_token", user.google_access_token)
        if token_data.get("refresh_token"):
            user.google_refresh_token = token_data["refresh_token"]
        user.token_expires_at = expires_at
        user.updated_at = datetime.now(UTC)
        session.commit()
        session.refresh(user)
        saved_path = auth_main._save_google_mcp_token_file(
            token_data, existing_refresh_token=user.google_refresh_token, user_id=user.user_id
        )
    return GoogleTokenRefreshResponse(
        refreshed=True,
        expires_at=expires_at,
        google_mcp_token_saved=True,
        user_token_path=str(saved_path),
    )


@router.post("/api/v1/auth/logout")
def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie("ops_session")
    return {"logged_out": True}

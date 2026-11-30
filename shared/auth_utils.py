from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import HTTPException, status

DEFAULT_ROLE = "developer"
DEFAULT_TENANT_ID = "default"


def create_jwt_token(
    sub: str,
    secret_key: str,
    *,
    algorithm: str = "HS256",
    expire_minutes: int = 1440,
    role: str = DEFAULT_ROLE,
    tenant_id: str = DEFAULT_TENANT_ID,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Create a signed JWT including RBAC `role` and multi-tenant `tenant_id` claims."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": sub,
        "role": (role or DEFAULT_ROLE).strip().lower(),
        "tenant_id": (tenant_id or DEFAULT_TENANT_ID).strip(),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expire_minutes)).timestamp()),
    }
    if extra_claims:
        for key, value in extra_claims.items():
            if key not in payload:
                payload[key] = value
    return jwt.encode(payload, secret_key, algorithm=algorithm)


def decode_jwt_token(token: str, secret_key: str, algorithm: str = "HS256") -> dict[str, Any]:
    """Verify and decode a Bearer JWT, defaulting missing role/tenant_id for backward compatibility."""
    try:
        decoded: dict[str, Any] = jwt.decode(token, secret_key, algorithms=[algorithm])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired JWT token",
        ) from exc
    decoded.setdefault("role", DEFAULT_ROLE)
    decoded.setdefault("tenant_id", DEFAULT_TENANT_ID)
    return decoded

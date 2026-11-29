import json
import logging
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_cached_tokens: dict[str, str] = {}


def load_google_access_token(token_path: str) -> str | None:
    """Return the cached or disk-stored Google OAuth access_token."""
    if token_path in _cached_tokens:
        return _cached_tokens[token_path]
    path = Path(token_path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        token = data.get("access_token")
        return str(token) if token else None
    except Exception:
        return None


def refresh_google_access_token(token_path: str) -> str | None:
    """Refresh an expired Google OAuth access_token using the saved refresh_token."""
    path = Path(token_path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        refresh_token = data.get("refresh_token")
        client_id = data.get("client_id")
        client_secret = data.get("client_secret")
        token_uri = data.get("token_uri") or "https://oauth2.googleapis.com/token"
        if not (refresh_token and client_id and client_secret):
            return None

        resp = httpx.post(
            token_uri,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        new_token = str(resp.json().get("access_token") or "")
        if not new_token:
            return None

        _cached_tokens[token_path] = new_token
        try:
            data["access_token"] = new_token
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            # Mounted read-only in some containers; in-memory cache still holds the fresh token
            pass
        return new_token
    except Exception as exc:
        logger.warning("Failed to refresh Google OAuth access token: %s", exc)
        return None


def google_api_request(
    method: str,
    url: str,
    token_path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> httpx.Response | None:
    """Call a Google Workspace REST API with automatic 401 token refresh + retry."""
    access_token = load_google_access_token(token_path)
    if not access_token:
        return None

    headers = {"Authorization": f"Bearer {access_token}"}
    if json_body is not None:
        headers["Content-Type"] = "application/json"

    resp = httpx.request(
        method,
        url,
        headers=headers,
        params=params,
        json=json_body,
        timeout=timeout,
    )
    if resp.status_code == 401:
        refreshed = refresh_google_access_token(token_path)
        if refreshed:
            headers["Authorization"] = f"Bearer {refreshed}"
            resp = httpx.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
                timeout=timeout,
            )
    return resp

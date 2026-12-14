"""In-cluster Kubernetes Secret sync for Google OAuth tokens (no-op outside K8s)."""

from __future__ import annotations

import base64
import json
import logging
import os
import ssl
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

_SA_DIR = Path("/var/run/secrets/kubernetes.io/serviceaccount")
_K8S_API = "https://kubernetes.default.svc"


def sync_google_oauth_k8s_secret(
    serialized_json: str,
    *,
    secret_name: str = "google-oauth-token",
    secret_key: str = "google_user_token.json",
) -> bool:
    """Patch the Kubernetes Secret holding Google OAuth credentials when running in-cluster."""
    tok_path = _SA_DIR / "token"
    ca_path = _SA_DIR / "ca.crt"
    ns_path = _SA_DIR / "namespace"
    if not (tok_path.exists() and ca_path.exists()):
        return False

    namespace = (
        os.getenv("K8S_NAMESPACE")
        or (ns_path.read_text(encoding="utf-8").strip() if ns_path.exists() else "")
        or "devworkspace-ops-crew"
    )
    try:
        token = tok_path.read_text(encoding="utf-8").strip()
        ctx = ssl.create_default_context(cafile=str(ca_path))
        payload = {
            "data": {
                secret_key: base64.b64encode(serialized_json.encode("utf-8")).decode("ascii")
            }
        }
        url = f"{_K8S_API}/api/v1/namespaces/{namespace}/secrets/{secret_name}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/merge-patch+json",
            },
            method="PATCH",
        )
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            if 200 <= resp.status < 300:
                logger.info("Synced K8s Secret %s/%s with fresh Google OAuth token", namespace, secret_name)
                return True
    except Exception as exc:
        logger.warning("Failed to sync K8s Secret %s/%s: %s", namespace, secret_name, exc)
    return False

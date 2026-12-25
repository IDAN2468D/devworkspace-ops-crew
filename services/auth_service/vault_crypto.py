"""Per-tenant BYOK Secrets Vault encryption (Fernet + HKDF-SHA256)."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from services.auth_service.config import get_auth_settings

_HKDF_INFO = b"devworkspace-saas-byok-vault-v1"


def _resolve_master_key_bytes(master_key: str | None = None) -> bytes:
    """Resolve the vault master key bytes from argument, env, or auth settings."""
    raw = (
        master_key
        if master_key is not None
        else os.getenv("SAAS_VAULT_MASTER_KEY") or get_auth_settings().saas_vault_master_key
    )
    if raw and raw.strip():
        return raw.strip().encode("utf-8")
    fallback = get_auth_settings().jwt_secret_key
    return f"vault-derived::{fallback}".encode()


def derive_tenant_fernet(tenant_id: str, master_key: str | None = None) -> Fernet:
    """Derive a tenant-isolated Fernet cipher using HKDF-SHA256 salted with tenant_id."""
    clean_tid = (tenant_id or "").strip()
    if not clean_tid:
        raise ValueError("tenant_id is required for vault key derivation.")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=clean_tid.encode("utf-8"),
        info=_HKDF_INFO,
    )
    derived_key = hkdf.derive(_resolve_master_key_bytes(master_key))
    return Fernet(base64.urlsafe_b64encode(derived_key))


def encrypt_secret(tenant_id: str, plaintext: str, master_key: str | None = None) -> str:
    """Encrypt a plaintext BYOK secret strictly bound to tenant_id."""
    if not plaintext:
        raise ValueError("secret_value must not be empty.")
    cipher = derive_tenant_fernet(tenant_id, master_key=master_key)
    return cipher.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(tenant_id: str, ciphertext: str, master_key: str | None = None) -> str:
    """Decrypt a stored ciphertext for tenant_id. Raises InvalidToken on tenant mismatch."""
    cipher = derive_tenant_fernet(tenant_id, master_key=master_key)
    return cipher.decrypt(ciphertext.encode("ascii")).decode("utf-8")


def verify_tenant_ciphertext(tenant_id: str, ciphertext: str, master_key: str | None = None) -> bool:
    """Return True if ciphertext decrypts cleanly under tenant_id without returning plaintext."""
    try:
        decrypt_secret(tenant_id, ciphertext, master_key=master_key)
        return True
    except (InvalidToken, ValueError):
        return False


def mask_secret(plaintext: str) -> str:
    """Return a zero-plaintext masked preview (e.g. 'ghp_1234567890abcdef' -> 'ghp_***cdef')."""
    value = plaintext or ""
    if len(value) >= 10:
        return f"{value[:4]}***{value[-4:]}"
    if len(value) >= 6:
        return f"{value[:2]}***{value[-2:]}"
    return "***"


def secret_fingerprint(plaintext: str) -> str:
    """Return a deterministic SHA-256 hex digest of the secret value."""
    return hashlib.sha256((plaintext or "").encode("utf-8")).hexdigest()

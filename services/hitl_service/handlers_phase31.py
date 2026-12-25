"""Phase 31 HITL v2 action handler & dry-run preview for SaaS BYOK secret rotation."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

_SECRET_KEYS = (
    "secret",
    "secret_value",
    "new_secret_value",
    "api_key",
    "token",
    "password",
    "plaintext",
)
EXECUTED_PHASE31_ACTIONS: list[dict[str, Any]] = []


def _extract_safe_fields(payload: dict[str, Any]) -> tuple[str, str, str]:
    tenant_id = str(payload.get("tenant_id") or "default").strip() or "default"
    provider = str(payload.get("provider") or "unknown").strip() or "unknown"
    operation = str(payload.get("operation") or "rotate").strip() or "rotate"
    return tenant_id, provider, operation


def build_phase31_dry_run_preview(action_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a zero-plaintext dry-run preview for saas_secret_rotate approval."""
    tenant_id, provider, operation = _extract_safe_fields(payload)
    return {
        "kind": "phase31_saas_vault",
        "action_type": action_type,
        "tenant_id": tenant_id,
        "provider": provider,
        "operation": operation,
        "summary_line": f"[BYOK Vault] {operation} secret for provider='{provider}' (tenant='{tenant_id}', HIGH HITL)",
    }


def execute_saas_secret_rotate(payload: dict[str, Any]) -> dict[str, Any]:
    """Record HITL approval for BYOK secret rotation without accepting or logging plaintext."""
    tenant_id, provider, operation = _extract_safe_fields(payload)
    if any(k in payload and payload.get(k) for k in _SECRET_KEYS):
        logger.warning(
            "Ignored plaintext secret field(s) in saas_secret_rotate payload (tenant=%s, provider=%s)",
            tenant_id,
            provider,
        )
    approved_at = datetime.now(UTC).isoformat()
    logger.info(
        "Executed saas_secret_rotate approval (tenant=%s, provider=%s, operation=%s)",
        tenant_id,
        provider,
        operation,
    )
    result: dict[str, Any] = {
        "status": "executed",
        "action_type": "saas_secret_rotate",
        "tenant_id": tenant_id,
        "provider": provider,
        "operation": operation,
        "hitl_approved": True,
        "approved_at": approved_at,
        "summary": f"אישור HITL לרוטציית סוד '{provider}' עבור Tenant '{tenant_id}' בוצע ({operation}).",
    }
    EXECUTED_PHASE31_ACTIONS.append(result)
    return result


PHASE31_HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "saas_secret_rotate": execute_saas_secret_rotate,
}

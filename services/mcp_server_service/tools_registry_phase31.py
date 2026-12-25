"""Phase 31 MCP tool specs (saas_tenant_provision #72 & saas_vault_manage #73, 71 -> 73)."""

from typing import Any

from services.mcp_server_service.tools_saas_tenant import saas_tenant_provision, saas_vault_manage

_ALL_ROLES: tuple[str, ...] = ("viewer", "operator", "developer", "admin")

PHASE31_TOOL_SPECS: dict[str, dict[str, Any]] = {
    "saas_tenant_provision": {
        "fn": saas_tenant_provision,
        "description": (
            "SaaS multi-tenant workspace provisioning: Read-Only inspection (`get_workspace`), "
            "workspace creation (`provision_workspace`), and 72h invite drafting (`propose_invite`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["get_workspace", "provision_workspace", "propose_invite"],
                    "default": "get_workspace",
                },
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
                "name": {"type": "string", "default": "", "maxLength": 120},
                "slug": {"type": "string", "default": "", "maxLength": 63},
                "email": {"type": "string", "default": "", "maxLength": 255},
                "invite_role": {
                    "type": "string",
                    "enum": ["owner", "admin", "developer", "viewer"],
                    "default": "developer",
                },
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
    "saas_vault_manage": {
        "fn": saas_vault_manage,
        "description": (
            "Per-tenant BYOK Secrets Vault manager (zero-plaintext): Read-Only masked metadata "
            "listing (`list_secrets_metadata`), and HITL-gated `propose_secret_rotate` / `propose_secret_delete`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list_secrets_metadata", "propose_secret_rotate", "propose_secret_delete"],
                    "default": "list_secrets_metadata",
                },
                "tenant_id": {"type": "string", "default": "default", "maxLength": 64},
                "provider": {"type": "string", "default": "", "maxLength": 64},
                "reason": {"type": "string", "default": "", "maxLength": 300},
            },
            "required": ["action"],
        },
        "required_roles": _ALL_ROLES,
    },
}

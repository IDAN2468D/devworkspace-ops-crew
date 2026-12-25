# saas-tenant-onboarding-vault Specification

## Purpose

Establishes self-service multi-tenant workspace provisioning, role-based member invitations, and a per-tenant encrypted BYOK Secrets Vault (`Fernet` / `AES-GCM`) in `services/auth_service/`, exposed via `api-gateway` and MCP tools `#72` (`saas_tenant_provision`) and `#73` (`saas_vault_manage`), with strict tenant isolation, masked metadata-only responses, Kafka audit events, and mandatory HITL gating (`saas_secret_rotate`) for secret rotation and deletion.

## ADDED Requirements

### Requirement: Self-service tenant workspace provisioning and member invitations
`services/auth_service/` SHALL expose `POST /api/v1/tenants`, `GET /api/v1/tenants/{tenant_id}`, `POST /api/v1/tenants/{tenant_id}/invites`, and `POST /api/v1/tenants/invites/{invite_token}/accept`. Creating a tenant MUST persist a unique `slug` and `tenant_id`, assign the creator as `owner` in `tenant_members`, default the plan tier to `"free"`, and publish `saas.tenant.provisioned`. Invites MUST expire after `72` hours and MUST NOT be accepted twice or after expiration.

#### Scenario: Authenticated user provisions a new tenant workspace
- **WHEN** an authenticated caller sends `POST /api/v1/tenants` with `name="Acme Ops"` and `slug="acme-ops"`
- **THEN** the service returns HTTP `201` with a generated `tenant_id`, `slug="acme-ops"`, `plan_tier="free"`, creator role `"owner"`, and publishes `saas.tenant.provisioned`

#### Scenario: Duplicate tenant slug is rejected
- **WHEN** a caller sends `POST /api/v1/tenants` with a `slug` that already exists
- **THEN** the service rejects the request with HTTP `409` (`TENANT_SLUG_CONFLICT`)

#### Scenario: Cross-tenant workspace inspection is blocked
- **WHEN** a caller whose authenticated `tenant_id` does not match `{tenant_id}` (and who is not a member of `{tenant_id}`) calls `GET /api/v1/tenants/{tenant_id}` or `POST /api/v1/tenants/{tenant_id}/invites`
- **THEN** the service returns HTTP `403` (`TENANT_ACCESS_DENIED`) without leaking tenant metadata

#### Scenario: Expired or already-used invite token is rejected
- **WHEN** a caller sends `POST /api/v1/tenants/invites/{invite_token}/accept` for an expired or already-accepted invite
- **THEN** the service returns HTTP `410` (`INVITE_EXPIRED_OR_USED`)

### Requirement: Per-tenant encrypted BYOK Secrets Vault with zero-plaintext responses
`services/auth_service/` SHALL encrypt every tenant BYOK secret at rest using `vault_crypto.py` (`Fernet` key derived from `SAAS_VAULT_MASTER_KEY` + `tenant_id` salt) before storing in `tenant_secrets`. `PUT /api/v1/tenants/{tenant_id}/secrets` and `GET /api/v1/tenants/{tenant_id}/secrets` MUST NEVER return plaintext secret values and SHALL return only `provider`, `masked_preview`, `fingerprint_sha256`, `key_version`, and `updated_at`.

#### Scenario: Admin stores a BYOK provider secret and receives masked metadata only
- **WHEN** an `owner` or `admin` of `tenant_id="t_acme"` calls `PUT /api/v1/tenants/t_acme/secrets` with `provider="github"` and `secret_value="ghp_1234567890abcdef"`
- **THEN** the service stores only ciphertext in `tenant_secrets`, returns HTTP `200` with `provider="github"`, `key_version=1`, `masked_preview="ghp_***cdef"`, and zero occurrences of the plaintext secret in the response body or logs

#### Scenario: Secret rotation and deletion require mandatory HITL approval
- **WHEN** a caller invokes `POST /api/v1/tenants/{tenant_id}/secrets/{provider}/rotate` or `DELETE /api/v1/tenants/{tenant_id}/secrets/{provider}` with `hitl_approved=false` (or without a valid HITL approval token)
- **THEN** the service returns HTTP `409` (`HITL_APPROVAL_REQUIRED`) referencing policy `saas_secret_rotate` (`risk_level="HIGH"`, `allow_auto_approve=false`) without mutating the stored ciphertext

#### Scenario: Approved secret rotation increments version and emits Kafka event
- **WHEN** an `admin` or `owner` invokes `POST /api/v1/tenants/{tenant_id}/secrets/{provider}/rotate` with `hitl_approved=true` and a new valid secret
- **THEN** the service increments `key_version`, overwrites the encrypted ciphertext, returns HTTP `200` with masked metadata, and publishes `saas.secret.rotated` (containing zero plaintext)

### Requirement: MCP Tools `#72` (`saas_tenant_provision`) and `#73` (`saas_vault_manage`) contracts and RBAC
The MCP server SHALL register tools `#72` (`saas_tenant_provision`) and `#73` (`saas_vault_manage`) in `tools_registry_phase31.py` (`71 -> 73`). Read-only actions SHALL return `read_only: true`, while state-changing vault proposals MUST enforce `hitl_required: true`, `executed: false`, and `allow_auto_approve: false` under `saas_secret_rotate`.

#### Scenario: Listing vault secrets via MCP returns masked metadata only
- **WHEN** `saas_vault_manage(action="list_secrets_metadata", tenant_id="t_acme")` is called
- **THEN** it returns `ok: true`, `read_only: true`, and a `secrets` list containing `provider`, `masked_preview`, and `key_version` with zero plaintext values

#### Scenario: Proposing secret rotation via MCP enforces HITL gate
- **WHEN** `saas_vault_manage(action="propose_secret_rotate", tenant_id="t_acme", provider="github")` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "saas_secret_rotate"`

#### Scenario: Unsupported action returns HTTP 400
- **WHEN** `saas_tenant_provision(action="drop_all_tenants")` or `saas_vault_manage(action="export_plaintext")` is called
- **THEN** the tool returns error code `INVALID_ACTION` (HTTP `400`)

# saas-billing-and-entitlements Specification

## Purpose

Adds the SaaS Billing & Entitlements microservice (`:8014`), MCP tool `#80` (`saas_billing_entitlements`), HITL policy `saas_plan_override`, and Telegram `/billing` commands for per-tenant plan tiers, MCP/token quota enforcement, and signed idempotent billing webhooks.

## ADDED Requirements

### Requirement: Per-tenant plan tiers and quota enforcement
`services/billing_service/entitlements.py` SHALL manage `free`, `pro`, and `enterprise` tiers per `tenant_id` with automatic DB table initialization (`CREATE TABLE IF NOT EXISTS`), meter monthly MCP calls and tokens, and return `429 QUOTA_EXCEEDED` when a tenant exceeds its plan cap.

#### Scenario: Exceeding free-tier MCP quota returns HTTP 429
- **WHEN** a `free` tenant with a limit of `100` calls attempts call `#101`
- **THEN** `check_and_consume_quota` rejects the call with `allowed=false`, `status_code=429`, and `error_code="QUOTA_EXCEEDED"`

### Requirement: Signed idempotent billing webhook ingestion
`services/billing_service/webhooks.py` SHALL verify HMAC-SHA256 webhook signatures, reject invalid signatures with `401`, deduplicate by `event_id`, and never store raw payment card data.

#### Scenario: Duplicate signed billing webhook is safely deduplicated
- **WHEN** the same signed `invoice.paid` webhook with `event_id="evt_123"` is received twice
- **THEN** the first call updates the tenant tier and the second returns `duplicate=true` without double-applying changes

### Requirement: MCP Tool `#80` (`saas_billing_entitlements`) and HITL plan override
The MCP server SHALL register tool `#80` (`saas_billing_entitlements`, `79 -> 80`) supporting `get_status`, `get_usage`, `check_quota`, and `propose_plan_override`, returning `INVALID_ACTION` (`400`) otherwise. `propose_plan_override` MUST enforce `hitl_required: true`, `executed: false`, and `allow_auto_approve: false`.

#### Scenario: Manual plan override requires mandatory HITL approval
- **WHEN** `saas_billing_entitlements(action="propose_plan_override", tenant_id="t_acme", target_plan="enterprise")` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "saas_plan_override"`

### Requirement: Telegram `/billing` command routing and admin RBAC
Telegram `/billing` (`billing_commands.py`) SHALL support `status`, `usage`, and `override` subcommands, restrict `override` to `admin` role, and wrap all upstream calls in `try/except`.

#### Scenario: Non-admin user cannot request a plan override via Telegram
- **WHEN** a `viewer` user sends `/billing override t_acme enterprise`
- **THEN** the bot rejects the request with a Hebrew RBAC permission error without calling the billing write endpoint

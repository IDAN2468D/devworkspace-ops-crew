# subscription-vampire-hunter Specification

## Purpose

Adds `SubscriptionVampireAgent` (#40), MCP tool `#78` (`subscription_vampire_audit`), HITL policy `subscription_cancel_draft`, and Telegram `/subs` commands to detect recurring charges, silent price hikes, duplicate plans, and annual burn in ILS per tenant.

## ADDED Requirements

### Requirement: Recurring subscription detection and annual burn calculation
`services/ops_agent_service/subscription_hunter.py` SHALL parse billing rows wrapped in `<untrusted_data source="subs_statement">`, detect recurring vendors, flag silent price increases (`>10%`) or duplicate plans, and compute monthly and annual burn in ILS.

#### Scenario: Detecting a silent price hike on a recurring streaming plan
- **WHEN** `scan_subscriptions` processes two consecutive charges for `"Netflix"` of `₪54.90` and `₪69.90`
- **THEN** it flags `price_hike_pct > 10.0`, computes the updated annual burn in ILS, and masks any payment card digits

### Requirement: Tenant-isolated subscription ledger with automatic DB initialization
`subscription_hunter.py` SHALL persist tracked subscriptions in SQLite with `CREATE TABLE IF NOT EXISTS` on first access and enforce strict `tenant_id` isolation on all reads and writes.

#### Scenario: Subscriptions are isolated per tenant
- **WHEN** a subscription for `"Spotify"` is stored under `tenant_id="default"`
- **THEN** `list_subscriptions(tenant_id="default")` includes `"Spotify"` while `list_subscriptions(tenant_id="other")` omits it

### Requirement: MCP Tool `#78` (`subscription_vampire_audit`) and HITL cancellation gate
The MCP server SHALL register tool `#78` (`subscription_vampire_audit`, `77 -> 78`) supporting `scan`, `list`, `burn_summary`, and `propose_cancel_draft`, returning `INVALID_ACTION` (`400`) otherwise. `propose_cancel_draft` MUST enforce `hitl_required: true`, `executed: false`, and `allow_auto_approve: false`.

#### Scenario: Proposing a cancellation draft requires mandatory HITL approval
- **WHEN** `subscription_vampire_audit(action="propose_cancel_draft", vendor="GymX", tenant_id="default")` is called
- **THEN** it returns `ok: true`, `hitl_required: true`, `executed: false`, `allow_auto_approve: false`, and `approval_action: "subscription_cancel_draft"`

#### Scenario: Unsupported action returns HTTP 400
- **WHEN** `subscription_vampire_audit(action="auto_cancel_all")` is called
- **THEN** it returns `ok: false`, `status_code: 400`, and `error_code: "INVALID_ACTION"`

### Requirement: Telegram `/subs` command routing and error resilience
Telegram `/subs` (`subs_commands.py`) SHALL support `scan`, `list`, `burn`, and `cancel` subcommands, format concise Hebrew RTL summaries, and wrap all upstream calls in `try/except`.

#### Scenario: Telegram `/subs burn` returns an annual spend summary
- **WHEN** a user sends `/subs burn` in Telegram
- **THEN** the bot replies with total monthly and annual ILS spend without exposing raw stack traces

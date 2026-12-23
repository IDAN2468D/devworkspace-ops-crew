# smart-clipboard-relay Specification

## Purpose

Adds a Zero-Trust Smart Clipboard & Context Handoff engine (`/clip get | set <text> | send <target>`) across Windows PC (`local_pc_bridge`), Android, and Telegram with PII/secret blocking, volatile TTL storage, metadata-only Kafka audit events (`clipboard.relayed`), and MCP tool #53 (`clipboard_relay`).

## Requirements

### Requirement: Admin-governed cross-device clipboard relay
The `notification_service` SHALL handle `/clip get`, `/clip set <text>`, and `/clip send <target>` enforcing `admin` RBAC and a `8192`-character limit.

#### Scenario: Non-admin user attempts clipboard access
- **WHEN** a Telegram user with `viewer` role sends `/clip get` or `/clip set hello`
- **THEN** the handler rejects the request with `status_code: 403` (`forbidden_admin_only`) without touching the PC bridge

#### Scenario: Admin relays safe snippet to PC clipboard
- **WHEN** an `admin` user sends `/clip set https://example.com`
- **THEN** the snippet is validated, written via the clipboard executor (or offline mock), stored with volatile TTL, and a metadata-only `clipboard.relayed` event is published

### Requirement: Secret and PII blocking with zero raw-content logging
The clipboard executor MUST detect and block/redact secret tokens (API keys, private keys, bearer tokens) and MUST exclude raw clipboard text from Kafka audit payloads.

#### Scenario: Reject raw API key or private key
- **WHEN** `set_clipboard` is called with text containing `ghp_` or `BEGIN PRIVATE KEY`
- **THEN** it blocks the relay with `error: "secret_detected"` and does not persist or transmit the secret

#### Scenario: Kafka event contains metadata only
- **WHEN** a safe snippet is relayed successfully
- **THEN** the published `clipboard.relayed` payload contains `char_count` and `redacted`, and MUST NOT contain the raw snippet string

### Requirement: MCP tool `clipboard_relay` (#53)
The `mcp_server_service` SHALL expose `clipboard_relay` restricted to `admin` role for governed agent handoffs.

#### Scenario: Admin calls `clipboard_relay` in dry-run preview
- **WHEN** `clipboard_relay(action="set", text="hello world", dry_run=True)` is invoked
- **THEN** it returns `ok: true`, `status: "dry_run"`, and `char_count: 11` without modifying the host clipboard

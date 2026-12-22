# android-and-pc-app-launcher Specification

## Purpose

Extends the Local PC Bridge allowlisted application catalog on Windows and adds an admin-governed Telegram `/phone` command to automatically launch allowlisted Android apps via a MacroDroid HTTPS webhook with Deep-Link fallback.

## Requirements

### Requirement: Expanded Windows allowlisted app catalog
The `local_pc_bridge` service SHALL expose an expanded allowlist of Windows applications resolved via deterministic executable paths with `shell=False`, rejecting any app key outside `PC_ALLOWED_APPS`.

#### Scenario: Launch newly allowlisted Windows app in dry-run mode
- **WHEN** `launch_app` is called with `app_name: "postman"` and `dry_run: true` while `postman` is in `allowed_apps`
- **THEN** it returns `status: "dry_run"` with a non-empty `dry_run_preview` referencing the resolved executable path

#### Scenario: Reject non-allowlisted Windows app
- **WHEN** `launch_app` is called with `app_name: "cmd"` which is not in `allowed_apps`
- **THEN** it raises `PermissionError` without spawning any process

### Requirement: Telegram Android app launcher with admin RBAC and allowlist
The `notification_service` SHALL handle `/phone apps` and `/phone open <app>` commands, enforcing `admin` RBAC and a strict `PHONE_ALLOWED_APPS` allowlist before dispatching an Android launch trigger.

#### Scenario: Non-admin user attempts to launch Android app
- **WHEN** a Telegram user with `viewer` role sends `/phone open waze`
- **THEN** the handler rejects the request with an authorization message and does not invoke the Android webhook client

#### Scenario: Admin lists allowed Android apps
- **WHEN** an `admin` user sends `/phone apps`
- **THEN** the handler replies with the configured allowlisted Android app keys without triggering any external webhook

#### Scenario: Admin launches allowlisted Android app via MacroDroid webhook
- **WHEN** an `admin` user sends `/phone open waze` and `PHONE_BRIDGE_WEBHOOK_URL` is configured with HTTPS
- **THEN** the handler dispatches a sanitized HTTPS trigger for `waze` and confirms launch to the user

#### Scenario: Reject non-allowlisted Android app
- **WHEN** an `admin` user sends `/phone open bank_app` which is not in `PHONE_ALLOWED_APPS`
- **THEN** the handler returns `ok: false` with an allowlist rejection message and does not call the webhook

### Requirement: Android webhook URL safety and Deep-Link fallback
The Android bridge client MUST enforce `https://` URLs for MacroDroid webhooks and provide a safe Deep-Link button fallback when no webhook URL is configured.

#### Scenario: Reject insecure non-HTTPS webhook URL
- **WHEN** the Android bridge client is initialized or invoked with an `http://` webhook URL
- **THEN** it refuses the request and returns a structured validation error

#### Scenario: Deep-Link fallback when webhook is unconfigured
- **WHEN** an `admin` user sends `/phone open waze` while `PHONE_BRIDGE_WEBHOOK_URL` is empty
- **THEN** the handler replies with a Telegram inline button pointing to the allowlisted `https://` Deep Link for `waze`

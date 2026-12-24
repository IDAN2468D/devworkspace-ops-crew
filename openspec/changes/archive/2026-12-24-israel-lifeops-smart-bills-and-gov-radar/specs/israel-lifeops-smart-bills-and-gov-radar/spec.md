# israel-lifeops-smart-bills-and-gov-radar Specification

## Purpose

Extends `israel_lifeops_service` (`:8013`) with proactive Israeli household bills and municipal/government renewal tracking (`israel_lifeops_radar`, MCP tool #65), including `bill_sha256` idempotency, `> 25%` rolling 3-period anomaly detection, escalating renewal windows (`30d`/`7d`/`overdue`), HITL-gated Hebrew inquiry/dispute drafting, PII redaction, `/bills` Telegram command, and Kafka events `il.lifeops.bill.anomaly` and `il.lifeops.renewal.alert`.

## ADDED Requirements

### Requirement: Idempotent Israeli bill ingestion and anomaly detection (`> 25%` threshold)
The `bills_radar` engine SHALL ingest normalized Israeli bill records across supported categories (`arnona`, `electricity`, `water`, `car_insurance`, `car_test`, `passport`, `drivers_license`), enforce idempotency via `bill_sha256` per `tenant_id`, and flag an anomaly when a new bill amount exceeds the rolling average of the previous 3 bills in the same category by more than `25.0%`.

#### Scenario: Duplicate bill upload is ignored safely
- **WHEN** `POST /api/v1/il/bills/ingest` is called twice for the same `tenant_id` with identical `bill_sha256`, `category="electricity"`, `provider="חברת החשמל"`, and `amount_ils=620.0`
- **THEN** the first call returns HTTP `200` with `deduplicated: false` and stores the record, and the second call returns HTTP `200` with `deduplicated: true` without duplicating history

#### Scenario: Water bill spikes above 25% rolling average
- **WHEN** a tenant has 3 prior `water` bills averaging `200.0` ILS and ingests a new `water` bill of `290.0` ILS (`+45.0%`)
- **THEN** the response includes `anomaly_detected: true`, `baseline_avg_ils: 200.0`, `delta_percent: 45.0`, and publishes a PII-stripped event to `il.lifeops.bill.anomaly`

### Requirement: Government and municipal renewal urgency radar
The `bills_radar` engine MUST evaluate tracked renewal deadlines against the current UTC date and classify each item as `overdue` (`days_remaining < 0`), `urgent_7d` (`0 <= days_remaining <= 7`), `upcoming_30d` (`8 <= days_remaining <= 30`), or `ok` (`days_remaining > 30`), emitting `il.lifeops.renewal.alert` for `urgent_7d` and `overdue` items.

#### Scenario: Upcoming vehicle test renewal triggers urgent alert
- **WHEN** `GET /api/v1/il/bills/radar?tenant_id=default` is called with a `car_test` renewal due in 5 days
- **THEN** the radar summary returns HTTP `200` with `urgency: "urgent_7d"`, `days_remaining: 5`, and includes the item in `urgent_alerts`

### Requirement: HITL-gated Hebrew dispute draft generation with strict PII redaction
The `POST /api/v1/il/bills/draft-dispute` endpoint SHALL generate a polite, structured Hebrew inquiry/dispute draft referencing the detected anomaly and baseline average, MUST strip raw Israeli ID numbers (9-digit Teudat Zehut), credit card numbers (PAN), and bank account numbers before logging or returning metadata, MUST wrap any untrusted OCR/email text in `<untrusted_data>`, and MUST return `hitl_required: true` with `sent: false` (never sending external messages automatically).

#### Scenario: Dispute draft generated for anomalous bill without sending
- **WHEN** `POST /api/v1/il/bills/draft-dispute` is called for an existing anomalous `bill_id` containing a raw 9-digit ID in notes
- **THEN** it returns HTTP `200` with `hitl_required: true`, `sent: false`, a Hebrew `draft_body` with the anomaly figures, and `pii_redacted: true` (zero raw 9-digit IDs in response or audit payload)

#### Scenario: Unknown bill ID returns 404
- **WHEN** `POST /api/v1/il/bills/draft-dispute` is called with a non-existent `bill_id`
- **THEN** it returns HTTP `404` with error code `BILL_NOT_FOUND`

### Requirement: MCP tool `israel_lifeops_radar` (#65) and RBAC enforcement
The `mcp_server_service` SHALL expose `israel_lifeops_radar` (MCP #65) supporting `action="radar"` (list upcoming renewals and bill anomalies), `action="ingest"` (record a bill or renewal), and `action="draft_dispute"` (generate HITL-gated Hebrew dispute draft), returning HTTP/JSON `400` (`INVALID_ACTION`) on unsupported actions and enforcing `shared/rbac_matrix.py` permissions (`403` `FORBIDDEN` on unauthorized roles).

#### Scenario: User queries radar summary via MCP #65
- **WHEN** `israel_lifeops_radar(action="radar", tenant_id="default")` is invoked by an authorized role
- **THEN** it returns `ok: true`, `anomalies`, `renewals`, `urgent_count`, and `total_monthly_bills_ils`

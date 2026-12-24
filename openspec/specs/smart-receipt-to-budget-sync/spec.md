# smart-receipt-to-budget-sync Specification

## Purpose

Connects OCR receipts from `document_ingestion_service` to automated monthly ILS category budgeting (`receipt_budget_sync`, MCP tool #62) with `doc_sha256` idempotency, `80%`/`100%` threshold alerts, `/budget` Telegram summary, and Kafka event `receipt.budget.synced`.

## Requirements

### Requirement: Idempotent receipt categorization and monthly ILS aggregation
The `budget_sync` engine SHALL classify ingested receipts into normalized categories (`groceries`, `fuel`, `dining`, `tech`, `other`) using Hebrew/English merchant heuristics and enforce idempotency by `doc_sha256` so duplicate uploads are never double-counted.

#### Scenario: Hebrew supermarket receipt is categorized once
- **WHEN** `sync_receipt_to_budget` is called twice with the same `doc_sha256`, `merchant="רמי לוי"`, and `total_ils=320.50`
- **THEN** the first call records `category="groceries"` and publishes `receipt.budget.synced`, and the second call returns `deduplicated: true` without increasing the monthly total

### Requirement: Budget threshold evaluation (`80%` warning, `100%` exceeded)
The `budget_sync` engine MUST compare each category's monthly spend against its configured ILS cap and emit `warning` at `>= 80%` and `exceeded` at `>= 100%`, wrapping untrusted OCR text in `<untrusted_data>` before any downstream LLM enrichment and stripping raw card numbers.

#### Scenario: Category spend crosses monthly cap
- **WHEN** a new receipt pushes `dining` spend from `750.0` to `1050.0` against a `1000.0` ILS cap
- **THEN** the sync result includes `alert_status: "exceeded"` and `utilization_percent: 105.0`

### Requirement: MCP tool `receipt_budget_sync` (#62)
The `mcp_server_service` SHALL expose `receipt_budget_sync` supporting `action="summary"` (monthly breakdown by category) and `action="sync"` (idempotent sync of a parsed receipt).

#### Scenario: User queries monthly budget summary via MCP
- **WHEN** `receipt_budget_sync(action="summary", month="2026-12")` is called
- **THEN** it returns `ok: true`, `month: "2026-12"`, `total_ils`, `categories`, and `alerts`

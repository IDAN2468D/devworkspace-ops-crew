# smart-file-drop-relay Specification

## Purpose

Adds a Zero-Trust bidirectional file and document relay (`/drop`) between Telegram, `local_pc_bridge`, and `document_ingestion_service` with strict extension allowlisting, path-traversal protection, size cap, metadata-only Kafka event `file.relayed`, and MCP tool #57 (`file_drop_relay`).

## Requirements

### Requirement: Extension allowlist and path-traversal guard
The `local_pc_bridge` file relay executor MUST restrict file operations exclusively to `DEVWORKSPACE_DROP_DIR`, reject any path containing `..`, drive letters, or symlinks escaping the drop root, reject executables (`.exe`, `.ps1`, `.bat`, `.sh`, `.dll`), and enforce a `15 MB` size cap.

#### Scenario: Reject path traversal attempt
- **WHEN** `save_drop_file(filename="../../Windows/System32/evil.txt", ...)` is invoked
- **THEN** the executor rejects the request with `error: "path_traversal_blocked"` without writing to disk

#### Scenario: Reject blocked executable extension
- **WHEN** `save_drop_file(filename="payload.ps1", ...)` is invoked
- **THEN** the executor rejects the request with `error: "extension_not_allowed"`

### Requirement: Optional RAG ingestion handoff on drop
When `index_in_rag=True` for supported text/PDF/image files, the relay handler SHALL forward the file metadata and content to `document_ingestion_service` and return `indexed: true` alongside `sha256_prefix`.

#### Scenario: Drop PDF with RAG indexing enabled
- **WHEN** an `admin` relays `invoice.pdf` with `index_in_rag=True` in dry-run or live mode
- **THEN** the response includes `ok: true`, `extension: ".pdf"`, `sha256_prefix`, and `indexed: true`

### Requirement: MCP tool `file_drop_relay` (#57)
The `mcp_server_service` SHALL expose `file_drop_relay` restricted to `admin` role, requiring HITL approval for pulling files from the PC to Telegram when `dry_run=False`.

#### Scenario: Non-admin attempts file drop
- **WHEN** a `viewer` calls `file_drop_relay(action="list")`
- **THEN** the tool rejects with `status_code: 403` (`forbidden_admin_only`)

# Tasks: Phase 41 — MCP Meta-Broker & Zero-Trust Federation Proxy (`mcp-meta-broker`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [x] **1. יצירת סכמות `shared/schemas_phase41_mcp_broker.py` (`<= 145 LOC`)**
  - הגדרת `McpBrokerRequest`, `UpstreamServerRecord`, `UpstreamToolSummary`, `McpBrokerResult`, קבועי תקרה (`MAX_TIMEOUT_SECONDS=15`, `MAX_RESPONSE_BYTES=32768`, `MAX_TOOLS_PER_SERVER=50`, `RATE_LIMIT_PER_MIN=30`) ו-Error Codes (`MCP_UPSTREAM_DENIED`, `MCP_TOOL_SHADOWING`, `MCP_SCHEMA_DRIFT`, `MCP_WRITE_REQUIRES_HITL`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase41_mcp_broker.py`

- [x] **2. יצירת שכבת האבטחה `services/mcp_server_service/mcp_broker_guard.py` (`<= 175 LOC`)**
  - מימוש אימות `https://` ציבורי וחסימת `http://`, `stdio://`, `localhost`, RFC1918 ו-Link-Local/Metadata (`403 MCP_UPSTREAM_DENIED`).
  - מימוש Anti-Shadowing מול `TOOL_REGISTRY`, חישוב `SHA-256` ל-Schema Pinning (Rug-Pull detection -> `409 MCP_SCHEMA_DRIFT`), ניקוי Tool Poisoning/PII ועיטוף `<untrusted_data source="upstream_mcp:<server_id>">`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/mcp_broker_guard.py`

- [x] **3. יצירת לקוח Streamable HTTP `services/mcp_server_service/mcp_broker_client.py` (`<= 185 LOC`)**
  - מימוש קריאות JSON-RPC 2.0 תחומות (`ping`, `tools/list`, `tools/call`) עם הזרקת `vault_secret_ref`, אכיפת timeout `<= 15s`, תקרת `<= 32KB`, Rate Limiter פר-tenant ו-Mock דטרמיניסטי ל-CI.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/mcp_broker_client.py`

- [x] **4. יצירת MCP Tool `#87` (`tools_mcp_broker.py` + `tools_registry_phase41.py`)**
  - מימוש `mcp_meta_broker` (`list_servers`, `health`, `discover_tools`, `invoke_read`, `propose_invoke_write`, `propose_register_server`, `propose_remove_server`) עם בידוד `tenant_id` ו-Fail-Closed write guard.
  - רישום ב-`TOOL_REGISTRY` (`86 -> 87` כלים) ו-`check_phase41_tool_role` (`viewer` קריאה בלבד, `operator+` ל-`propose_invoke_write`, `admin` ל-`propose_register_server` ו-`propose_remove_server`).
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [x] **5. יצירת HITL Handlers `services/hitl_service/handlers_phase41.py` (`<= 160 LOC`)**
  - רישום `mcp_broker_register_server` (`CRITICAL`, `admin`, `allow_auto_approve=False`, `ttl_seconds=600`), `mcp_broker_remove_server` (`HIGH`, `admin`) ו-`mcp_broker_invoke_write` (`HIGH`/`CRITICAL`) עם `AuditLedgerSigner` ו-`dry_run_preview`.
  - **אימות:** `uv run --with ruff ruff check services/hitl_service/handlers_phase41.py`

- [x] **6. יצירת Agent `#48` (`agents_mcp_broker.py`) ופקודת טלגרם `/mcp` (`mcp_broker_commands.py`)**
  - חיבור `McpMetaBrokerAgent` (`#48`) ל-`domain_router.py` תחת דומיין `mcp_broker`.
  - הוספת `/mcp [list | health | discover | call | register | remove]` עם כרטיסי HTML מוגני XSS וכפתורי Inline.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/agents_mcp_broker.py services/notification_service/services/mcp_broker_commands.py`

- [x] **7. כתיבת טסטים `tests/test_phase41_mcp_broker.py` ואימות שערים מלא**
  - כיסוי: `list_servers`/`health`/`discover_tools`/`invoke_read`, חסימת SSRF/`stdio`/`169.254.169.254` (`403`), Anti-Shadowing (`403`), Rug-Pull Schema Drift (`409` + quarantine), ניקוי Tool Poisoning/PII, בידוד `tenant_id`, RBAC + HITL `HIGH`/`CRITICAL`, Agent `#48` ופקודת `/mcp`.
  - **אימות סופי:**
    ```powershell
    openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check .
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase41_mcp_broker.py -q
    ```

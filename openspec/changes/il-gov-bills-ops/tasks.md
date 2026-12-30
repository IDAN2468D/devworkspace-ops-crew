# Tasks: Phase 42 — Israel Gov, Bills & Appeals Autopilot (`il-gov-bills-ops`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [ ] **1. יצירת סכמות `shared/schemas_phase42_il_bills.py` (`<= 145 LOC`)**
  - הגדרת `IlBillsRequest`, `ParsedIlBill`, `BillAnomaly`, `RenewalItem`, `IlBillsResult`, קבועי תקרה (`MAX_DOC_BYTES=32768`, `ANOMALY_SPIKE_PCT=25.0`) ו-Error Codes (`IL_BILL_PAYMENT_FORBIDDEN`, `IL_BILL_DOC_TOO_LARGE`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase42_il_bills.py`

- [ ] **2. יצירת מפענח ומנקה PII `services/mcp_server_service/il_bills_parser.py` (`<= 175 LOC`)**
  - מימוש `parse_il_bill`, מיסוך ת"ז (9 ספרות), כרטיסי אשראי וחשבונות בנק, ניקוי Prompt Injection ועיטוף `<untrusted_data source="il_bill_doc">`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/il_bills_parser.py`

- [ ] **3. יצירת מנתח חריגות וערעורים `services/mcp_server_service/il_bills_analyzer.py` (`<= 180 LOC`)**
  - מימוש `detect_anomalies` (`>= 25%` וזיהוי כפילויות), `list_renewals` (`30/14/3` ימים) ו-`draft_appeal_letter` בעברית רשמית עם הערת non-legal-advice.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/il_bills_analyzer.py`

- [ ] **4. יצירת MCP Tool `#88` (`tools_il_bills.py` + `tools_registry_phase42.py`)**
  - מימוש `il_gov_bills_ops`, בידוד `tenant_id`, חסימת תשלום אוטומטי (`403 IL_BILL_PAYMENT_FORBIDDEN`) ורישום ב-`TOOL_REGISTRY` (`87 -> 88`).
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [ ] **5. יצירת HITL Handlers `services/hitl_service/handlers_phase42.py` (`<= 150 LOC`)**
  - רישום `il_bills_save_record` (`MEDIUM`, `operator+`) ו-`il_bills_send_appeal` (`CRITICAL`, `admin`, `allow_auto_approve=False`, `ttl_seconds=600`, `AuditLedgerSigner`).
  - **אימות:** `uv run --with ruff ruff check services/hitl_service/handlers_phase42.py`

- [ ] **6. יצירת Agent `#49` (`agents_il_bills.py`) ופקודת טלגרם `/bills` (`il_bills_commands.py`)**
  - חיבור `IsraelBillsAppealsAgent` (`#49`) לדומיין `il_bills_ops` ב-`domain_router.py` והוספת `/bills` עם כרטיסי HTML מוגני XSS וכפתורי Inline.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/agents_il_bills.py services/notification_service/services/il_bills_commands.py`

- [ ] **7. כתיבת טסטים `tests/test_phase42_il_bills.py` ואימות שערים מלא**
  - כיסוי: `parse_il_bill`, מיסוך PII ו-Prompt Injection, `detect_anomalies`, `list_renewals`, `draft_appeal_letter`, חסימת תשלום (`403`), RBAC + HITL `MEDIUM`/`CRITICAL`, Agent `#49` ופקודת `/bills`.
  - **אימות סופי:**
    ```powershell
    npx --no-install openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check .
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase42_il_bills.py -q
    ```

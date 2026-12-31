# Tasks: Phase 42 — Israeli Bureaucracy, Bills & Appeals Ops (`il-gov-bills-ops`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [x] **1. יצירת סכמות `shared/schemas_phase42_il_bills.py` (`<= 145 LOC`)**
  - הגדרת קבועים (`MAX_DOC_BYTES=32768`, `ANOMALY_SPIKE_PCT=25.0`, `RENEWAL_ALERT_DAYS=(30, 14, 3)`, `IL_BILLS_UNTRUSTED_SOURCE="il_bill_doc"`, `IL_BILL_PAYMENT_FORBIDDEN`, `IL_BILL_DOC_TOO_LARGE`, `FORBIDDEN_PAYMENT_ACTIONS`), enums (`IlBillsAction`, `IlBillCategory`, `RenewalSeverity`, `AnomalySeverity`) ומודלים (`IlBillsRequest`, `ParsedIlBill`, `BillAnomaly`, `RenewalItem`, `IlBillsResult`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase42_il_bills.py`

- [x] **2. יצירת מפענח מקומי `services/mcp_server_service/il_bills_parser.py` (`<= 175 LOC`)**
  - מימוש `parse_il_bill` HE/EN דטרמיניסטי (`<= 32768` bytes), מיסוך `[REDACTED_IL_ID]`, `[REDACTED_CARD]`, `[REDACTED_BANK_ACCOUNT]`, נטרול Prompt Injection ועיטוף `<untrusted_data source="il_bill_doc">`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/il_bills_parser.py`

- [x] **3. יצירת מנתח ומאגר SQLite `services/mcp_server_service/il_bills_analyzer.py` (`<= 180 LOC`)**
  - מימוש `detect_anomalies` (`>= 25.0%` + זיהוי חיובים כפולים), `list_renewals` (`30/14/3` ב-SQLite מבודד `tenant_id`), ו-`draft_appeal_letter` (טיוטה רשמית בעברית עם הבהרה שאינה ייעוץ משפטי).
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/il_bills_analyzer.py`

- [x] **4. יצירת MCP Tool `#88` (`tools_il_bills.py` `<= 180 LOC` + `tools_registry_phase42.py` `<= 75 LOC`)**
  - מימוש `il_gov_bills_ops`, חסימת תשלום קשיחה (`403 IL_BILL_PAYMENT_FORBIDDEN`), בידוד `tenant_id`, ייצוא `PHASE42_STRICT_TENANT_TOOLS`, חיווט ב-`tools_registry.py` (`87 -> 88`) ו-`server.py`.
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [x] **5. יצירת HITL Handlers `services/hitl_service/handlers_phase42.py` (`<= 150 LOC`)**
  - רישום `il_bills_save_record` (`MEDIUM`, `operator+`) ו-`il_bills_send_appeal` (`CRITICAL`, `admin`, `allow_auto_approve=False`, `ttl_seconds=600`, `AuditLedgerSigner`), עדכון `policies.yaml`, `handlers.py` ו-`Dockerfile`.
  - **אימות:** `uv run --with ruff ruff check services/hitl_service/handlers_phase42.py`

- [x] **6. יצירת Agent `#49` (`agents_il_bills.py` `<= 130 LOC`) ופקודת טלגרם `/bills` (`il_bills_commands.py` `<= 175 LOC`)**
  - רישום `IsraelBillsAppealsAgent` (`#49`) תחת דומיין `il_bills_ops` דרך `domain_router_phase35.py` (שמירת `domain_router.py <= 200 LOC`).
  - מימוש `/bills [summary | parse | anomalies | renewals | appeal | save | send]` (כולל `radar`/`urgent`), כרטיסי HTML מוגני XSS וכפתורי Inline ב-`command_router_phase35.py`, `command_router.py`, `telegram.py` ו-`telegram_polling.py`.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/ services/notification_service/`

- [x] **7. כתיבת טסטים `tests/test_phase42_il_bills.py`, עדכון מונה `87 -> 88` ואימות שערים מלא**
  - כיסוי מלא לכל הדרישות, בדיקות אבטחה ובידוד `tenant_id`.
  - **אימות סופי:**
    ```bash
    npx --no-install openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check .
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase42_il_bills.py -v
    ```

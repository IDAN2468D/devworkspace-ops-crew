# Tasks: Phase 38 — Autonomous Browser-Use Agent (`autonomous-browser-use-agent`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [x] **1. יצירת סכמות `shared/schemas_phase38_browser.py` (`<= 140 LOC`)**
  - הגדרת `BrowserStep`, `BrowserTaskRequest`, `BrowserOfferItem`, `BrowserTaskResult`, וקבועי תקרה (`MAX_STEPS=8`, `MAX_SITES=3`, `MAX_BUDGET_SECONDS=30`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase38_browser.py`

- [x] **2. יצירת מנוע הגלישה `services/local_pc_bridge/browser_use_executor.py` (`<= 185 LOC`)**
  - מימוש `run_browser_task` עם תמיכה ב-Playwright (כשהוא זמין ובמצב חי) וב-Mock דטרמיניסטי ל-CI.
  - אכיפת HTTPS-only, חסימת SSRF/IP פרטי ו-`HARD_DENY_WINDOW_TOKENS`, מיסוך PII ועיטוף `<untrusted_data source="web_browser">`.
  - **אימות:** `uv run --with ruff ruff check services/local_pc_bridge/browser_use_executor.py`

- [x] **3. יצירת MCP Tool `#84` (`tools_browser_use.py` + `tools_registry_phase38.py`)**
  - מימוש `autonomous_browser_use` (`compare`, `browse`, `status`, `propose_submit`), בידוד `tenant_id`, ו-RBAC (`viewer` לקריאה בלבד, `admin` ל-`propose_submit`).
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [x] **4. יצירת HITL Handler `services/hitl_service/handlers_phase38.py` (`<= 130 LOC`)**
  - רישום `browser_use_submit_action` כ-`CRITICAL` (`allow_auto_approve=False`, `ttl_seconds=600`) עם חתימת `AuditLedgerSigner` ו-`dry_run_preview`.
  - **אימות:** `uv run --with ruff ruff check services/hitl_service/handlers_phase38.py`

- [x] **5. יצירת Agent `#45` (`agents_browser_use.py`) ופקודת טלגרם `/browse` (`browse_commands.py`)**
  - חיבור `AutonomousBrowserAgent` ל-`domain_router.py` (`browser_ops`) לטקסט חופשי של השוואת מוצרים ומשימות אתרים.
  - הוספת `/browse` ב-`command_router` עם כרטיס HTML השוואתי מעוצב וכפתור אופציונלי לשמירת הסיכום ב-Notepad דרך `/autopilot`.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/agents_browser_use.py services/notification_service/services/browse_commands.py`

- [x] **6. כתיבת טסטים `tests/test_phase38_browser_use.py` והרצת שערי אימות מלאים**
  - כיסוי: השוואת מוצרים מובנית, תקרת צעדים/אתרים (`400`), חסימת SSRF/בנקים (`403`), ניטרול Prompt Injection, RBAC + HITL `CRITICAL`, סוכן `#45`, ופקודת `/browse`.
  - **אימות סופי:**
    ```powershell
    openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check .
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase38_browser_use.py -q
    ```

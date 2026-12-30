# Tasks: Phase 43 — Second Brain & Knowledge Graph (`second-brain-graph-ops`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [x] **1. יצירת סכמות `shared/schemas_phase43_second_brain.py` (`<= 145 LOC`)**
  - הגדרת קבועים (`MAX_DEPTH=3`, `MAX_NODES=50`, `MAX_SOURCE_BYTES=32768`, `BRAIN_UNTRUSTED_SOURCE="brain_source"`, `BRAIN_SOURCE_DENIED`, `BRAIN_DEPTH_EXCEEDED`, `BRAIN_NOT_FOUND`, `BRAIN_INVALID_INPUT`, `FORBIDDEN`, `BRAIN_INGEST_ACTION`, `BRAIN_MERGE_ACTION`, `BRAIN_PRUNE_ACTION`, `BRAIN_ERROR_STATUS`), exception `SecondBrainError`, עזר `wrap_untrusted_brain_text`, ומודלים (`SecondBrainRequest`, `GraphNode`, `GraphEdge`, `GraphPathResult`, `SecondBrainResult`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase43_second_brain.py` — PASS (`140 LOC`)

- [x] **2. יצירת שומר קליטה ו-SSRF `services/mcp_server_service/brain_ingest_guard.py` (`<= 170 LOC`)**
  - אימות `https://` ציבורי בלבד וחסימת `http://`, `file://`, `ftp://`, `javascript:`, `localhost`, `.local`, ו-IP פרטי/Loopback/Link-Local/Metadata בקוד `403 BRAIN_SOURCE_DENIED`, אכיפת `MAX_SOURCE_BYTES=32768`, מיסוך סודות ו-PII (`[REDACTED_IL_ID]` ועוד), ונטרול Prompt Injection ב-`<untrusted_data source="brain_source">`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/brain_ingest_guard.py` — PASS (`155 LOC`)

- [x] **3. יצירת מאגר גרף מקומי `services/mcp_server_service/brain_graph_store.py` (`<= 185 LOC`)**
  - מימוש טבלאות `nodes`/`edges` ב-SQLite מקומי עם בידוד `tenant_id` קשיח, חיפוש BFS תחום (`MAX_DEPTH=3` -> `400 BRAIN_DEPTH_EXCEEDED`, `MAX_NODES=50`), `find_contradictions`, `weekly_digest`, `merge_nodes`, ו-`prune_subgraph`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/brain_graph_store.py` — PASS (`176 LOC`)

- [x] **4. יצירת MCP Tool `#89` (`tools_second_brain.py` `<= 180 LOC` + `tools_registry_phase43.py` `<= 75 LOC`)**
  - מימוש `second_brain_graph_ops` עם `caller_role="viewer"`, אכיפת RBAC ו-HITL v2 (`executed_write=False`), ייצוא `PHASE43_STRICT_TENANT_TOOLS`, חיווט ב-`tools_registry.py` (`88 -> 89`, `192 LOC`) ו-`server.py` (`194 LOC`).
  - **אימות:** `uv run python scripts/check_line_limits.py` — PASS (`178 LOC` + `66 LOC`)

- [x] **5. יצירת HITL Handlers `services/hitl_service/handlers_phase43.py` (`<= 155 LOC`)**
  - רישום `brain_ingest_source` (`MEDIUM`, `ttl_seconds=900`, `operator+`), `brain_merge_nodes` (`HIGH`, `ttl_seconds=900`, `operator+`), ו-`brain_prune_subgraph` (`CRITICAL`, `ttl_seconds=600`, `admin` בלבד, `allow_auto_approve=False`, `AuditLedgerSigner`), עדכון `policies.yaml` ו-`handlers.py` (`191 LOC`; `services/hitl_service/Dockerfile` ללא שינוי — כבר מעתיק `shared/`, `audit_service/ledger_signer.py` ו-`hitl_service/`).
  - **אימות:** `uv run --with ruff ruff check services/hitl_service/handlers_phase43.py` — PASS (`152 LOC`)

- [x] **6. יצירת Agent `#50` (`agents_second_brain.py` `<= 130 LOC`) ופקודת טלגרם `/brain` (`<= 175 LOC`)**
  - רישום `SecondBrainGraphAgent` (`#50`) תחת דומיין `second_brain` ב-`domain_router_phase35.py` (`87 LOC`, `domain_router.py` `200 LOC`, העברת `caller_role` ו-`tenant_id`), עדכון `services/ops_agent_service/Dockerfile`.
  - מימוש `/brain [query | path | ingest | contradictions | digest | merge | prune]` עם כרטיסי HTML מוגני XSS וכפתורי Inline ב-`notification_service` (`brain_commands.py` `172 LOC`).
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/ services/notification_service/` — PASS

- [x] **7. כתיבת טסטים `tests/test_phase43_second_brain.py`, עדכון מונה `88 -> 89` ואימות שערים מלא**
  - כיסוי SSRF, `MAX_SOURCE_BYTES`, PII/injection, בידוד `tenant_id`, BFS `MAX_DEPTH`/`MAX_NODES`, סתירות, digest, RBAC/HITL, Agent `#50`, Telegram `/brain` ועדכון `39` קבצי בדיקה קיימים (`44` assertions: `88 -> 89`).
  - תוקנו 2 ממצאים בזמן הרצת הבדיקות: מיסוך plain `token=...` ב-`brain_ingest_guard.py` והגבלת `visited_count <= MAX_NODES (50)` ב-`brain_graph_store.py`.
  - **אימות סופי:**
    - `uv run python scripts/check_line_limits.py` — PASS
    - `git diff --name-only app/` — PASS (ריק)
    - `uv run --with ruff ruff check .` — PASS
    - `pytest tests/test_phase42_il_bills.py tests/test_phase43_second_brain.py -v` — PASS (`18 passed`)
    - `pytest tests/ -q` — PASS (`887 passed`)
    - `python -m evals.runner --mode deterministic --strict` — PASS (`171/171`, `100.00%`)
    - `docker compose config -q` — PASS
- [ ] **8. שערים חיצוניים (לא זמינים ב-VM המקומי — אימות ב-PR)**
  - `openspec` CLI לא מותקן ב-VM (`npx --no-install openspec validate --all --strict` unavailable) — אימות OpenSpec יתבצע ב-PR CI.
  - `coderabbit` CLI לא מותקן ב-VM — מסתמכים על ביקורת PR מרוחקת (`@coderabbitai full review`).

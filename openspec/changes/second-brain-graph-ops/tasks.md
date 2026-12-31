# Tasks: Phase 43 — Second Brain & Personal Knowledge Graph MCP (`second-brain-graph-ops`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [ ] **1. יצירת סכמות `shared/schemas_phase43_second_brain.py` (`<= 145 LOC`)**
  - הגדרת `SecondBrainRequest`, `GraphNode`, `GraphEdge`, `GraphPathResult`, `SecondBrainResult`, תקרות (`MAX_DEPTH=3`, `MAX_NODES=50`, `MAX_SOURCE_BYTES=32768`) ו-Error Codes (`BRAIN_SOURCE_DENIED`, `BRAIN_DEPTH_EXCEEDED`).
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase43_second_brain.py`

- [ ] **2. יצירת שער קליטה מאובטח `services/mcp_server_service/brain_ingest_guard.py` (`<= 170 LOC`)**
  - מימוש אימות `https` ציבורי וחסימת SSRF (`403 BRAIN_SOURCE_DENIED`), מיסוך סודות/PII, ניקוי Prompt Injection ועיטוף `<untrusted_data source="brain_source">`.
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/brain_ingest_guard.py`

- [ ] **3. יצירת מנוע גרף ידע `services/mcp_server_service/brain_graph_store.py` (`<= 185 LOC`)**
  - מימוש SQLite Graph מבודד `tenant_id`, חיפוש BFS תחום (`<= 3` hops, `<= 50` צמתים), זיהוי סתירות (`find_contradictions`) וסיכום שבועי (`weekly_digest`).
  - **אימות:** `uv run --with ruff ruff check services/mcp_server_service/brain_graph_store.py`

- [ ] **4. יצירת MCP Tool `#89` (`tools_second_brain.py` + `tools_registry_phase43.py`)**
  - מימוש `second_brain_graph_ops`, בידוד `tenant_id`, RBAC ורישום ב-`TOOL_REGISTRY` (`88 -> 89`).
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [ ] **5. יצירת HITL Handlers `services/hitl_service/handlers_phase43.py` (`<= 155 LOC`)**
  - רישום `brain_ingest_source` (`MEDIUM`, `operator+`), `brain_merge_nodes` (`HIGH`, `operator+`) ו-`brain_prune_subgraph` (`CRITICAL`, `admin`, `allow_auto_approve=False`, `ttl_seconds=600`, `AuditLedgerSigner`).
  - **אימות:** `uv run --with ruff ruff check services/hitl_service/handlers_phase43.py`

- [ ] **6. יצירת Agent `#50` (`agents_second_brain.py`) ופקודת טלגרם `/brain` (`brain_commands.py`)**
  - חיבור `SecondBrainGraphAgent` (`#50`) לדומיין `second_brain` ב-`domain_router.py` והוספת `/brain` עם כרטיסי HTML מוגני XSS וכפתורי Inline.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/agents_second_brain.py services/notification_service/services/brain_commands.py`

- [ ] **7. כתיבת טסטים `tests/test_phase43_second_brain.py` ואימות שערים מלא**
  - כיסוי: `query_graph`, `graph_traverse` (`<= 3` hops + `400`), `find_contradictions`, `weekly_digest`, חסימת SSRF (`403`), ניקוי Prompt Injection/PII, בידוד `tenant_id`, RBAC + HITL `MEDIUM`/`HIGH`/`CRITICAL`, Agent `#50` ופקודת `/brain`.
  - **אימות סופי:**
    ```powershell
    npx --no-install openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check .
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase43_second_brain.py -q
    ```

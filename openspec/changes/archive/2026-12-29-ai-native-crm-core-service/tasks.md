# Tasks: Phase 40 — AI-Native CRM Core Service (`ai-native-crm-core-service`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [x] **1. יצירת סכמות, נושאי Kafka ו-RBAC (`shared/schemas_phase40_crm.py`, `<= 160 LOC`)**
  - הגדרת `DealStage`, `CRMCompany`, `CRMContact`, `CRMLead`, `CRMDeal`, `CRMActivity`, `CRMPipelineSummary`, ונושאי Kafka (`crm.lead.created`, `crm.deal.stage_changed`, `crm.activity.logged`) ב-`shared/events_topics.py`.
  - **אימות:** `uv run --with ruff ruff check shared/schemas_phase40_crm.py`

- [x] **2. בניית מיקרוסרוויס `services/crm_service/` (`:8015`, כל מודול `<= 190 LOC`)**
  - יצירת `config.py`, `store.py` (בידוד `tenant_id` קשיח + ולידציית שלבים), `main.py` (`GET /health`, `/api/v1/crm/*`), `Dockerfile` ו-`requirements.txt`.
  - הוספת השירות ל-`docker-compose.yml` (`${CRM_SERVICE_HOST_PORT:-8016}:8015` כדי למנוע התנגשות עם `search-service` ב-`8015:8005`) ו-`infra/k8s/base/`.
  - **אימות:** `uv run --with ruff ruff check services/crm_service/ && docker compose config -q`

- [x] **3. יצירת Gateway Proxy (`services/api_gateway/crm_proxy.py`, `<= 120 LOC`)**
  - חיווט `/api/v1/crm/*` ב-`services/api_gateway/main.py` עם אכיפת JWT, RBAC ו-`tenant_id`.
  - **אימות:** `uv run --with ruff ruff check services/api_gateway/crm_proxy.py`

- [x] **4. יצירת MCP Tool `#86` (`tools_crm.py` + `tools_registry_phase40.py`) ו-HITL Handlers (`handlers_phase40.py`)**
  - מימוש `crm_core_ops` (`pipeline`, `leads`, `deal`, `timeline`, `search`, `propose_create_lead`, `propose_stage_transition`), עיטוף `<untrusted_data source="crm_notes">` ו-RBAC (`check_phase40_tool_role`).
  - רישום `crm_create_lead` (`MEDIUM`) ו-`crm_stage_transition` (`HIGH`, או `CRITICAL` + `admin` ל-`won`/`lost` או `>= 50000`, `allow_auto_approve=False`, `ttl=600s`, `AuditLedgerSigner`).
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [x] **5. יצירת Agent `#47` (`agents_crm_ops.py`) ופקודת טלגרם `/crm` (`crm_commands.py`)**
  - חיבור `CRMCorePipelineAgent` ל-`domain_router.py` (`crm_ops`) לטקסט חופשי בעברית ובאנגלית.
  - הוספת `/crm [pipeline | leads | deal <id> | add <name> | stage <deal_id> <stage>]` עם כרטיסי HTML מוגני XSS וכפתורי Inline.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/agents_crm_ops.py services/notification_service/services/crm_commands.py`

- [x] **6. כתיבת טסטים `tests/test_phase40_crm_core.py`, אימות שערים מלא ופריסה ב-`k3s`**
  - כיסוי: בידוד `tenant_id` (`404` חוצה-tenant), שלבים לא חוקיים (`400`), Prompt-Injection בהערות, RBAC (`viewer` חסום ב-`403`), HITL `MEDIUM`/`HIGH`/`CRITICAL`, Agent `#47` ופקודת `/crm`.
  - **אימות סופי:**
    ```powershell
    openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check .
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase40_crm_core.py -q
    ```

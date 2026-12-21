# Master Prompt — Phases 19–23: Service Expansion Suite (`devworkspace-ops-crew`)

> **יעד ביצוע:** Antigravity / Jules / Coding Agent  
> **ענפי יעד (ענף ו-PR נפרד לכל שלב מתוך `origin/main`):**  
> - `feat/phase19-webhook-ingestion-service`  
> - `feat/phase20-document-ingestion-service`  
> - `feat/phase21-memory-consolidation-service`  
> - `feat/phase22-pc-bridge-gui-layer2`  
> - `feat/phase23-israel-lifeops-service`  
> **מקורות אמת (כבר מעודכנים בריפו):** `AGENTS.md`, `docs/PRD.md` (Phases 19–23), `docs/SPEC.md` (Phases 19–23), `docs/PLAN.md` (Phases 19–23), `docs/STATE.md`  
> **בסיס מאומת (`Phase 18.5`):** `11` מיקרוסרוויסים + `local_pc_bridge` (`127.0.0.1:8787`) · `34` סוכנים · `40` מחברי MCP Read-Only · `34` כלי MCP Gateway · `560/560` pytest · `96/96` Evals (`--strict`) · `0` חריגות `<=200 LOC` · `0` עריכות ב-`app/`

---

## משימה

ממש מקצה לקצה את **5 שלבי ההרחבה (`Phases 19–23`)** ב-`devworkspace-ops-crew` לפי מסמכי ה-Spec-First שכבר הוטמעו בריפו:
1. **Phase 19 — `webhook_ingestion_service` (`:8010`)**: פיצול Webhooks מ-`api_gateway`, אימות HMAC, Deduplication ב-`Redis`, ו-`ops.dlq` Replay.
2. **Phase 20 — `document_ingestion_service` (`:8011`)**: OCR בעברית/אנגלית, חילוץ מובנה מקבלות/חשבוניות/חוזים ל-`PostgreSQL`, אינדוקס אוטומטי ב-`rag_service`, וסוכן #35 (`DocumentIngestionAgent`).
3. **Phase 21 — `memory_consolidation_service` (`:8012`)**: זיכרון אפיזודי/סמנטי אסינכרוני מ-Kafka, פתרון סתירות, דעיכת זיכרון (`decay`), בידוד `tenant_id`, ופקודת `/memory` בטלגרם.
4. **Phase 22 — `local_pc_bridge` Layer 2 (`127.0.0.1:8787`)**: שדרוג ה-Bridge המקומי לשליטת GUI מבוקרת (חלונות, צילום מסך עם מיסוך PII, לחיצות והקלדה) תחת `CRITICAL` HITL + חתימת Ledger + Kill Switch.
5. **Phase 23 — `israel_lifeops_service` (`:8013`) & `IsraelLifeOpsAgent` (#36)**: תחבורה ציבורית (GTFS/רכבת ישראל), מעקב חבילות, מסעדות (`Ontopo` Read-Only + קישור הזמנה), השוואת מחירי סופרמרקטים, תזמון בוקר ופקודות `/il`.

כל שלב חייב לשמור על תאימות מלאה לאחור לכל `560` הבדיקות הקיימות, על עבודה אופליין דטרמיניסטית מלאה ב-CI (`InMemory` / Deterministic Fallbacks ללא קריאות רשת או GUI חי), ועל כללי `AGENTS.md`.

---

## כללי ברזל (חובה לפני כל כתיבת קוד)

1. **תקרת 200 שורות קוד (`<=200 LOC`):** כל קובץ Python חדש או מעודכן תחת `services/`, `shared/`, `evals/` ו-`tests/` חייב להיות **עד 200 שורות** (`scripts/check_line_limits.py` חייב לעבור עם `0` חריגות).
2. **אפס עריכות ב-`app/`:** אין לגעת בתיקיית המונולית המורשת `app/` (`git diff --name-only app/` חייב להישאר ריק).
3. **Zero-Trust Security & HITL Zero-Bypass:**
   - **Webhooks (Phase 19):** אימות `HMAC-SHA256` בזמן קבוע (`hmac.compare_digest`) + חלון אנטי-Replay (`<=300s`). פעולת `webhook_dlq_replay` מחייבת `admin` RBAC ומדיניות `HIGH` ב-`HITL v2`.
   - **Documents (Phase 20):** מגבלת גודל קובץ (`<=15MB`), Allowlist פורמטים (`pdf`, `png`, `jpg`, `webp`), Pre-LLM PII Redaction ועטיפת `<untrusted_data>` לכל טקסט שחולץ.
   - **Memory (Phase 21):** בידוד קשיח לפי `tenant_id`, חסימת שמירת PII רגיש/סודות, ומדיניות `MEDIUM` ב-`HITL v2` לפעולת `memory_forget_fact`.
   - **PC Bridge Layer 2 (Phase 22):** Bind קשיח ל-`127.0.0.1:8787` בלבד, Window Allowlist + Hard Deny-List קשיח לחלונות רגישים (בנקים, מנהלי סיסמאות, `1Password`/`Bitwarden`, חלונות UAC/Admin, `regedit`), מיסוך PII בצילום מסך, ו-`pc_gui_action` נעול כ-`CRITICAL` (`allow_auto_approve: false`, `dry_run_preview` חובה, חתימה ב-`ledger_signer.py`). במצב Kill Switch כל הנתיבים (למעט `/health`) מחזירים `503`.
   - **Israel Life-Ops (Phase 23):** מחברי `Read-Only` בלבד עם עטיפת `<untrusted_data>` ו-Offline Deterministic Fallbacks ל-CI.
4. **לעולם אל תעלה סודות ל-Git:** אין לגעת ב-`.env` או `secrets/`. שמור סודות חדשים אך ורק ב-`.env.example` וב-`infra/k8s/base/secret.example.yaml` (לעולם לא ב-`configmap.yaml`).
5. **סביבת הרצה (Windows vs. Linux Cloud):**
   - בהרצה מקומית ב-Windows Antigravity IDE — הקדם `cmd /c` לכל פקודת טרמינל.
   - בהרצה בענן Linux (Jules / CI) — השמט `cmd /c` והחלף `> nul` ב-`> /dev/null`.

---

## שלבי המימוש המפורטים (`Phase 19` עד `Phase 23`)

### Phase 19 — `webhook_ingestion_service` (`:8010`)
- **שלב 19.0 — סכמות ו-Kafka (`shared/`):**
  - צור `shared/schemas_phase19.py` (`<=200 LOC`): `WebhookEnvelope`, `WebhookVerifyResult`, `DLQEventRecord`, `DLQReplayRequest`, `DLQReplayResult`.
  - עדכן `shared/events_topics.py` (`<=200 LOC`): הוסף `webhook.received`, `webhook.rejected`, `webhook.dlq.replayed`.
- **שלב 19.1 — שירות קליטת ה-Webhooks (`services/webhook_ingestion_service/`):**
  - צור `__init__.py`, `config.py` (`PORT=8010`, חלון Replay `300s`, מפתחות חתימה לפי ספק), `verifiers.py` (`github`, `gmail`, `alertmanager`, `whatsapp` ב-`HMAC-SHA256`), `dedup.py` (`Redis` + `InMemoryDedupStore` אופליין לפי `(provider, delivery_id)`), `dlq_replay.py` (קריאת `ops.dlq` ו-Replay עם Audit Trail), `main.py` (`GET /health`, `POST /webhooks/{provider}`, `GET /api/v1/webhooks/dlq`, `POST /api/v1/webhooks/dlq/{event_id}/replay`), ו-`Dockerfile`.
  - חווט Proxy מ-`services/api_gateway/` ל-`webhook_ingestion_service` בלי לשבור נתיבי Webhooks קיימים.
- **שלב 19.2 — MCP, HITL ותשתית:**
  - צור `services/mcp_server_service/tools_webhooks.py` (`<=200 LOC`) עם `webhook_dlq_list` (Read-Only) ו-`webhook_dlq_replay` (`HIGH`), ורשום ב-`tools_registry_ext.py` (`34 -> 36`).
  - הוסף מדיניות `webhook_dlq_replay` (`HIGH`, `allow_auto_approve: false`) ב-`services/hitl_service/policies.yaml` + Handler תואם.
  - עדכן `.env.example`, `docker-compose.yml`, `infra/k8s/base/`.
- **שלב 19.3 — בדיקות, Postman ו-Evals:**
  - כתוב `tests/test_phase19_webhook_ingestion.py` (`<=200 LOC`), הוסף תיקייה `19 - Webhook Ingestion (Phase 19)` ב-Postman ו-`4` תרחישי Evals (**`100/100`**).

### Phase 20 — `document_ingestion_service` (`:8011`)
- **שלב 20.0 — סכמות, Kafka ומיגרציה:**
  - צור `shared/schemas_phase20.py` (`<=200 LOC`): `DocumentUploadRequest`, `OCRPageResult`, `StructuredReceipt`, `StructuredContract`, `DocumentIngestionRecord`, `DocumentQueryRequest`.
  - עדכן `shared/events_topics.py`: הוסף `doc.uploaded`, `doc.ingested`, `doc.failed`.
  - צור מיגרציית `Alembic 003` עם טבלת `ingested_documents` (כולל `tenant_id`, `doc_type`, `structured_json`, `sha256`, `created_at`).
- **שלב 20.1 — מנוע OCR ופרסרים (`services/document_ingestion_service/`):**
  - צור `__init__.py`, `config.py` (`PORT=8011`, `MAX_FILE_BYTES=15MB`, `heb+eng`), `ocr_engine.py` (מתאם OCR/Vision + `DeterministicMockOCREngine` + Pre-LLM PII Redaction), `parsers.py` (חילוץ קבלות/חשבוניות: ספק, תאריך, סכום, מטבע, מע"מ, שורות פריטים; וחילוץ טבלאות/סעיפים מחוזים), `store.py` (`PostgreSQL` + `InMemoryDocumentStore` + פרסום `doc.ingested`), `main.py` (`GET /health`, `POST /api/v1/documents/ingest`, `GET /api/v1/documents/{doc_id}`, `POST /api/v1/documents/query`), ו-`Dockerfile`.
  - חבר מאזין `doc.ingested` ב-`services/rag_service/` לאינדוקס אוטומטי ב-`ChromaDB`.
- **שלב 20.2 — MCP, סוכן #35 וטלגרם:**
  - צור `services/mcp_server_service/tools_documents.py` (`doc_ingest_file`, `doc_query_structured`, `doc_get_receipt_summary`, `36 -> 39`).
  - צור `services/ops_agent_service/agents_documents.py` (סוכן #35 `DocumentIngestionAgent` + `<untrusted_data>`) וחווט ל-`domain_router.py` (HE/EN: קבלה, חשבונית, חוזה, PDF, סרוק, OCR).
  - הוסף קליטת קבצים/תמונות ב-`services/notification_service/` להעברה ל-`document_ingestion_service`.
- **שלב 20.3 — בדיקות, Postman ו-Evals:**
  - כתוב `tests/test_phase20_document_ingestion.py` (`<=200 LOC`), הוסף תיקייה `20 - Document Ingestion (Phase 20)` ב-Postman ו-`4` תרחישי Evals (**`104/104`**).

### Phase 21 — `memory_consolidation_service` (`:8012`)
- **שלב 21.0 — סכמות, Kafka וטבלה:**
  - צור `shared/schemas_phase21.py` (`<=200 LOC`): `MemoryFact`, `MemoryConsolidationBatch`, `MemoryConflictResolution`, `MemoryQueryRequest`, `MemoryForgetRequest`.
  - עדכן `shared/events_topics.py`: הוסף `memory.consolidated`, `memory.conflict.resolved`, `memory.purged`.
  - הוסף טבלת `consolidated_memories` ל-`Alembic 003` (כולל `tenant_id`, `category`, `confidence`, `decay_score`, `superseded_by`).
- **שלב 21.1 — מנוע גיבוש זיכרון (`services/memory_consolidation_service/`):**
  - צור `__init__.py`, `config.py` (`PORT=8012`, `MEMORY_DECAY_HALF_LIFE_DAYS`, סף ביטחון `>=0.65`), `extractor.py` (זיקוק עובדות מ-`agent_runs` ותוצאות HITL עם סינון PII רגיש), `conflict_resolver.py` (פתרון סתירות וסימון `superseded_by` + חישוב `decay_score`), `store.py` (`PostgreSQL` + סנכרון `ChromaDB` + `InMemoryMemoryStore` אופליין), `main.py` (`GET /health`, `POST /api/v1/memory/consolidate`, `POST /api/v1/memory/search`, `GET /api/v1/memory/facts`, `DELETE /api/v1/memory/facts/{fact_id}`), ו-`Dockerfile`.
- **שלב 21.2 — MCP, HITL וטלגרם:**
  - צור `services/mcp_server_service/tools_memory.py` (`memory_search_consolidated`, `memory_list_facts`, `memory_forget_fact`, `39 -> 42`).
  - הוסף מדיניות `memory_forget_fact` (`MEDIUM`) ב-`services/hitl_service/policies.yaml`.
  - צור `services/notification_service/services/memory_commands.py` (`/memory list|search|forget`) וחווט ל-`command_router.py`.
- **שלב 21.3 — בדיקות, Postman ו-Evals:**
  - כתוב `tests/test_phase21_memory_consolidation.py` (`<=200 LOC`), הוסף תיקייה `21 - Memory Consolidation (Phase 21)` ב-Postman ו-`4` תרחישי Evals (**`108/108`**).

### Phase 22 — `local_pc_bridge` Layer 2 (Governed GUI & Screen Automation, `127.0.0.1:8787`)
- **שלב 22.0 — סכמות ו-Kafka:**
  - צור `shared/schemas_phase22.py` (`<=200 LOC`): `PCWindowInfo`, `PCScreenCaptureRequest`, `PCScreenCaptureResult`, `PCGuiActionRequest`, `PCGuiActionResult`.
  - עדכן `shared/events_topics.py`: הוסף `pc.gui.requested`, `pc.gui.executed`, `pc.screen.captured`.
- **שלב 22.1 — הרחבת ה-Bridge (`services/local_pc_bridge/`):**
  - צור `gui_guard.py` (`<=200 LOC`): `PC_ALLOWED_GUI_WINDOWS` Allowlist, Hard Deny-List קשיח (בנקים, `1Password`/`Bitwarden`/KeePass, UAC/Admin, `regedit`), ומיסוך PII על Metadata/טקסט מצילום מסך.
  - צור `gui_executors.py` (`<=200 LOC`): `list_windows`, `capture_screen` (רזולוציה מוגבלת + Redaction), `focus_window`, `gui_click`, `gui_type_text` — כולם עם `dry_run=True` כברירת מחדל ו-Deterministic Mock אופליין ל-CI.
  - עדכן `services/local_pc_bridge/main.py`: הוסף `GET /pc/gui/windows`, `POST /pc/gui/screen`, `POST /pc/gui/action` (מוגני HMAC + Kill Switch `503`).
- **שלב 22.2 — MCP, HITL (`CRITICAL`) וטלגרם:**
  - צור `services/mcp_server_service/tools_pc_bridge_gui.py` (`pc_list_windows`, `pc_capture_screen`, `pc_gui_action`, `42 -> 45`).
  - צור `services/hitl_service/handlers_phase22.py` ועדכן `policies.yaml` במדיניות `pc_gui_action` (`CRITICAL`, `allow_auto_approve: false`, `ttl_seconds: 600`, חתימת `ledger_signer.py`).
  - הרחב את `services/notification_service/services/pc_commands.py` בפקודות `/pc windows` ו-`/pc screen` (לצד `/pc stop`).
- **שלב 22.3 — בדיקות, Postman ו-Evals:**
  - כתוב `tests/test_phase22_pc_bridge_gui.py` (`<=200 LOC`), הוסף תיקייה `22 - Local PC Bridge Layer 2 (Phase 22)` ב-Postman ו-`4` תרחישי Evals (**`112/112`**).

### Phase 23 — `israel_lifeops_service` (`:8013`) & `IsraelLifeOpsAgent` (#36)
- **שלב 23.0 — סכמות ו-Kafka:**
  - צור `shared/schemas_phase23.py` (`<=200 LOC`): `ILTransitRequest`, `ILTransitDeparture`, `ILPackageTrackRequest`, `ILPackageStatus`, `ILDiningSearchRequest`, `ILGroceryCompareRequest`.
  - עדכן `shared/events_topics.py`: הוסף `lifeops.il.alert`, `lifeops.il.briefing`.
- **שלב 23.1 — שירות Life-Ops ישראלי (`services/israel_lifeops_service/`):**
  - צור `__init__.py`, `config.py` (`PORT=8013`, ברירת מחדל אזור, Timeout קשיח, `IL_LIFEOPS_OFFLINE_FALLBACK=true` ל-CI).
  - צור `transit_gtfs.py` (GTFS / רכבת ישראל / קווי אוטובוס), `packages_il.py` (דואר ישראל ושליחויות), `dining_ontopo.py` (חיפוש שולחנות Read-Only + קישור הזמנה), `prices_il.py` (השוואת מחירי סופרמרקטים לפי עיר/רשת), `main.py` (`GET /health`, `POST /api/v1/il/transit`, `POST /api/v1/il/packages`, `POST /api/v1/il/dining`, `POST /api/v1/il/prices`), ו-`Dockerfile`.
- **שלב 23.2 — MCP, סוכן #36, Scheduler וטלגרם:**
  - צור `services/mcp_server_service/tools_israel_lifeops.py` (`il_transit_next_departures`, `il_track_package`, `il_find_restaurant_tables`, `il_compare_grocery_prices`, `45 -> 49` כלי MCP ו-`40 -> 44` מחברי Read-Only).
  - צור `services/ops_agent_service/agents_israel_lifeops.py` (סוכן #36 `IsraelLifeOpsAgent` + `<untrusted_data>`) וחווט ל-`domain_router.py` (HE/EN: רכבת, אוטובוס, קו, חבילה, דואר, משלוח, מסעדה, אונטופו, סופר, מחירים).
  - הוסף עבודת תדריך בוקר ב-`services/scheduler_service/` (תחבורה + חבילות פעילות) ופקודות `/il transit|pkg|eat` ב-`services/notification_service/`.
- **שלב 23.3 — בדיקות, Postman, תשתיות ו-Evals:**
  - כתוב `tests/test_phase23_israel_lifeops.py` (`<=200 LOC`), הוסף תיקייה `23 - Israel Life-Ops (Phase 23)` ב-Postman ו-`4` תרחישי Evals (**`116/116`**).
  - עדכן `.env.example`, `docker-compose.yml`, `infra/k8s/base/configmap.yaml`, `infra/k8s/base/secret.example.yaml`, וסמן `[x]` ב-`docs/PLAN.md` וב-`docs/STATE.md` רק לאחר מעבר מלא של כל השערים.

---

## שער אימות, ביקורת קוד ו-PR (חובה בסיום כל שלב — `AGENTS.md` סעיפים 5–6)

1. **אימות תיעוד ו-API עם `Context7`:** אמת שימוש בספריות חדשות/מעודכנות (`resolve-library-id` → `query-docs`) מול `requirements.txt`.
2. **ביקורת קוד ואבטחה עם `CodeRabbit`:** הרץ `coderabbit review --agent` מקומית אם מותקן (או הסתמך על `@coderabbitai full review` האוטומטי ב-PR) ותקן ממצאי `critical` / `major`.
3. **הרצת 8 פקודות האימות (Windows Antigravity IDE — הקדם `cmd /c`; ב-Linux השמט `cmd /c`):**

```bash
cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py
cmd /c uvx ruff check .
cmd /c uv run --with-requirements requirements.txt pytest tests/ -v
cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict
cmd /c docker compose config -q
cmd /c kubectl kustomize infra/k8s/overlays/local > nul
cmd /c kubectl kustomize infra/k8s/overlays/prod > nul
git diff --name-only app/
```

4. **העלאה ל-GitHub ב-PR נפרד לכל שלב:** פתח ענף ייעודי מתוך `origin/main` (אין דחיפה ישירה ל-`main`), צור Commit בפורמט `Conventional Commits`, ופתח PR עם `Summary`, `Key Changes`, `Verification` ו-`Related Issues`.

---

## תוצר סופי נדרש בסיום כל שלב
- טבלת סיכום של כל הקבצים שנוצרו/עודכנו + מספר שורות (`<=200 LOC`).
- פלט מאומת של כל 8 הפקודות למעלה (`0` חריגות `200 LOC`, `0` שגיאות `ruff`, כל הבדיקות עוברות, **`100 -> 104 -> 108 -> 112 -> 116` Evals**, `0` שינויים ב-`app/`).
- קישור ל-PR שנפתח וסטטוס `ci.yml` + `CodeRabbit`.

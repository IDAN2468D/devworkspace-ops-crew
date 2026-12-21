# Master Prompt — Phase 23.5: Live Persistence, K8s Overlays & Warning Cleanup (`devworkspace-ops-crew`)

> **יעד ביצוע:** Antigravity / Jules / Coding Agent  
> **ענף יעד:** `feat/phase23-5-live-hardening-cleanup` (מתוך `origin/main` המעודכן `5878a6c`)  
> **מקורות אמת:** `AGENTS.md`, `docs/SPEC.md` (Phases 19–23), `docs/PLAN.md`, `docs/STATE.md`  
> **בסיס מאומת (`Phase 23`):** `591 passed` (`2 warnings`) · `116/116` Evals (`--strict`) · `0` חריגות `<=200 LOC` · `0` שגיאות `ruff` · `0` עריכות ב-`app/`

---

## משימה

סגור ב-PR אחד נקי וממוקד את כל **4 זנבות ההקשחה** שתועדו בסיום `Phases 19–23`, כך שהשירותים החדשים יעבדו ב-100% Live Persistence מול `PostgreSQL` ו-Kubernetes (`local`/`prod`) עם **`0 warnings`** ב-`pytest`.

---

## כללי ברזל (חובה לפני כל כתיבת קוד)

1. **תקרת 200 שורות קוד (`<=200 LOC`):** כל קובץ `.py` חדש או מעודכן תחת `services/`, `shared/`, `evals/` ו-`tests/` חייב להישאר **עד 200 שורות** (`scripts/check_line_limits.py` = `0` חריגות). אם `store.py` מתקרב לתקרה — פצל את שאילתות ה-SQL למודול עזר ייעודי (`pg_queries.py` / `pg_store.py`).
2. **אפס עריכות ב-`app/`:** `git diff --name-only app/` חייב להישאר ריק.
3. **תאימות מלאה לאופליין (`CI`):** כל השאילתות ב-`PostgresDocumentStore` וב-`PostgresMemoryStore` חייבות לשמור על `InMemory` Fallback אוטומטי כש-`enabled=False` או כשאין חיבור DB, בלי לשבור אף אחד מ-`591` הטסטים הקיימים.
4. **אפס סודות ב-Git:** אין לגעת ב-`.env` או `secrets/`.

---

## שלבי המימוש (`23.5.1` עד `23.5.5`)

### 23.5.1 — Live PostgreSQL Reads/Queries ב-`document_ingestion_service`
- עדכן את `PostgresDocumentStore` ב-`services/document_ingestion_service/store.py` (או פצל ל-`services/document_ingestion_service/pg_store.py` כדי לשמור `<=200 LOC`):
  - ממש קריאה אמיתית מ-`ingested_documents` (ב-`SQLAlchemy text(...)` פרמטרי בלבד) עבור `get_by_sha256`, `get`, `query` (סינון לפי `tenant_id`, `doc_type`, `vendor`, `search_text`, `min_total`, `max_total`, `LIMIT`), ו-`receipt_summary`.
  - שמור Fallback שקט ל-`InMemoryDocumentStore` אם `self._engine is None` או במקרה שגיאת DB.
- הוסף בדיקת SQLite in-memory (`sqlite:///:memory:`) ב-`tests/test_phase23_5_hardening.py` (`<=200 LOC`) המוכיחה שמירה, קריאה מחדש ממופע `PostgresDocumentStore` נקי (סימולציית Restart), ו-`receipt_summary` מתוך DB.

### 23.5.2 — Live PostgreSQL Reads/Search/Delete ב-`memory_consolidation_service`
- עדכן את `PostgresMemoryStore` ב-`services/memory_consolidation_service/store.py` (או פצל ל-`services/memory_consolidation_service/pg_store.py` כדי לשמור `<=200 LOC`):
  - ממש קריאה, רשימה, חיפוש ומחיקה (`DELETE` / עדכון `superseded_by`) מול טבלת `consolidated_memories` עם בידוד קשיח לפי `tenant_id` וסנכרון ל-`ChromaSyncAdapter`.
  - שמור Fallback אוטומטי ל-`InMemoryMemoryStore` במצב אופליין.
- הוסף בדיקת SQLite in-memory ב-`tests/test_phase23_5_hardening.py` המוכיחה התמדה, בידוד `tenant_id` ומחיקה בין שני מופעי Store נפרדים.

### 23.5.3 — אבטחת URL Encoding במצב Live ב-`israel_lifeops_service`
- עדכן את `services/israel_lifeops_service/packages_il.py` (שורה `67`):
  - ייבא `from urllib.parse import quote` וקודד את מספר המעקב עם `quote(req.tracking_number.strip(), safe="")` לפני בניית נתיב ה-URL ב-`httpx.get(...)`.
- הוסף בדיקת רגרסיה ב-`tests/test_phase23_5_hardening.py` המוודאת שמספר מעקב עם `/` או `../` מקודד כבטוח ולא מבצע Path Traversal ב-URL.

### 23.5.4 — סנכרון Kubernetes Overlays (`local` + `prod`)
- עדכן את `infra/k8s/overlays/local/kustomization.yaml` (ו-`patch-local.yaml` אם נדרש) עבור 4 השירותים החדשים: `webhook-ingestion-service`, `document-ingestion-service`, `memory-consolidation-service`, `israel-lifeops-service` (תגיות תמונה מקומיות, `imagePullPolicy: IfNotPresent`, ומשאבים מותאמים ל-Docker Desktop).
- עדכן את `infra/k8s/overlays/prod/network-policy.yaml` כך שיאפשר תעבורת Ingress/Egress מאובטחת (Least-Privilege) עבור 4 השירותים החדשים מול `api-gateway`, `mcp-server-service`, `ops-agent-service`, `notification-service`, `rag-service`, `postgres`, `redis`, `kafka`.

### 23.5.5 — ניקוי 2 ה-Warnings ב-`pytest` (`0 warnings`)
- **`services/document_ingestion_service/main.py` (שורה `106`):** החלף `status.HTTP_413_REQUEST_ENTITY_TOO_LARGE` ב-`status.HTTP_413_CONTENT_TOO_LARGE`.
- **`shared/schemas_phase17.py` (שורה `23`):** טפל באזהרת הצללת `schema_json` של Pydantic v2 בלי לשבור אף API או טסט קיים (בדוק את כל המופעים של `schema_json` בריפו לפני שינוי, והעדף פתרון תואם-לאחור מלא או `warnings` ממוקד רק אם שמירת שם השדה הכרחית).
- ודא ש-`pytest tests/ -v` עובר עם **`0 warnings`**.

---

## שער אימות, ביקורת קוד ו-PR (חובה לפני סיום — `AGENTS.md`)

1. אמת ספריות ב-`Context7` (אם נדרש) והרץ `CodeRabbit` מקומית אם זמין (או דרך `@coderabbitai full review` ב-PR).
2. הרץ את כל 8 פקודות האימות (ב-Windows Antigravity IDE עם `cmd /c`; ב-Linux Cloud ללא `cmd /c`):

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

3. עדכן את `docs/STATE.md` בסעיף `Phase 23.5` רק לאחר מעבר מלא של כל 8 הפקודות, ופתח PR מסודר בענף `feat/phase23-5-live-hardening-cleanup`.

---

## תוצר סופי נדרש
- טבלת קבצים שנוצרו/עודכנו + מספר שורות (`<=200 LOC`).
- פלט אימות של 8 הפקודות (`0 warnings` ב-`pytest`, `116/116` Evals, `0` חריגות `200 LOC`, `0` שינויים ב-`app/`).
- קישור ל-PR.

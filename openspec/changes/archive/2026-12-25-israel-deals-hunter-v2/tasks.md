# Tasks — `israel-deals-hunter-v2` (Phase 33)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות משותפות, Kafka ו-RBAC
- [x] **1.1** יצירת `shared/schemas_deals_v2.py` (`<= 140 LOC`) עם כל סכמות ה-History, Compare, Import 18% VAT, Link-to-Deals ו-Hot Deals.
- [x] **1.2** הוספת `TOPIC_IL_DEALS_HOT_DIGEST` ב-`shared/events_topics.py` ורישום `il_deals_intelligence` ב-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c uvx ruff check shared/`

## 2. מנוע היסטוריה, גרף PNG ו-Shopping Intelligence (`israel_lifeops_service`)
- [x] **2.1** יצירת `services/israel_lifeops_service/deals_history.py` (`<= 165 LOC`) עם טבלה אוטומטית פר-`tenant_id`, זיהוי מבצע מזויף/שפל היסטורי ורינדור PNG בזיכרון.
- [x] **2.2** יצירת `services/israel_lifeops_service/deals_intelligence.py` (`<= 185 LOC`) עבור `compare_products`, `calculate_import_cost` (`18%` מע"מ מעל `$75`), `extract_product_from_url` (עם הגנת SSRF) ו-`fetch_hot_deals`.
- [x] **2.3** עדכון `deals_il.py` (מע"מ `18%` + שמירת snapshot היסטורי) וחשיפת הנתיבים ב-`services/israel_lifeops_service/main.py`.
  - **אימות:** `cmd /c uvx ruff check services/israel_lifeops_service/`

## 3. כלי MCP `#75` (`il_deals_intelligence`)
- [x] **3.1** יצירת `services/mcp_server_service/tools_deals_v2.py` (`<= 155 LOC`) ו-`tools_registry_deals_v2.py` (`<= 85 LOC`), וצירוף ב-`tools_registry.py` (`74 -> 75`).
  - **אימות:** `cmd /c uvx ruff check services/mcp_server_service/`

## 4. טלגרם v2 (`deals_v2_commands.py`), Scheduler ו-Dockerfiles
- [x] **4.1** יצירת `services/notification_service/services/deals_v2_commands.py` (`<= 175 LOC`) ועדכון `deals_commands.py` ו-`deals_ui.py` (מע"מ `18%`, שליחת גרף ב-`sendPhoto`, תמיכה ב-Link-to-Deals ו-Photo-to-Deals עם `try/except` מלא).
- [x] **4.2** יצירת `services/scheduler_service/deals_hot_job.py` (`<= 115 LOC`) ועדכון ה-`Dockerfile` של `israel_lifeops_service`, `notification_service` ו-`mcp_server_service`.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/ services/scheduler_service/`

## 5. בדיקות, Evals, אימות ופריסה חיה
- [x] **5.1** יצירת `tests/test_israel_deals_v2.py` (`<= 195 LOC`), עדכון ספירת כלי ה-MCP (`74 -> 75`), והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [x] **5.2** הרצת כל שערי האימות מה-`AGENTS.md`:
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`
  - `openspec validate --all --strict`

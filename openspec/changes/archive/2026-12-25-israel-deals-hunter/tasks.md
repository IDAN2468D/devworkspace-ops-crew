# Tasks — `israel-deals-hunter` (Phase 32)

> **שער אישור קשיח (Human Gate):** אין להתחיל במימוש הקוד לפני אישור מפורש של המשתמש על `proposal.md`, `spec.md`, `design.md` ו-`tasks.md`.

## 1. סכמות משותפות, Kafka ו-RBAC
- [x] **1.1** יצירת `shared/schemas_deals_il.py` (`<= 120 LOC`) עם `DealOffer`, `DealsSearchRequest`, `DealsSearchResponse`, `PriceWatchCreateRequest`, `PriceWatchRecord`.
- [x] **1.2** הוספת `TOPIC_IL_DEALS_PRICE_DROP` ב-`shared/events_topics.py` ורישום `il_deals_hunter` ב-`shared/rbac_matrix.py`.
  - **אימות:** `cmd /c uvx ruff check shared/`

## 2. מנוע סריקת מבצעים, המרת מטבע ו-Watchlist (`israel_lifeops_service`)
- [x] **2.1** יצירת `services/israel_lifeops_service/deals_il.py` (`<= 185 LOC`) עם Allowlist ל-7 החנויות (`KSP`, `Ivory`, `Bug`, `LastPrice`, `Zap`, `Amazon`, `AliExpress`), המרת `USD/EUR → ILS`, דגל מע"מ `>$75`, סינון אביזרים, `<untrusted_data>` ו-`offline_fallback`.
- [x] **2.2** יצירת `services/israel_lifeops_service/deals_watchlist.py` (`<= 145 LOC`) וחיווט נקודות הקצה ב-`services/israel_lifeops_service/main.py`.
  - **אימות:** `cmd /c uvx ruff check services/israel_lifeops_service/`

## 3. סוכן `#37` (`IsraelDealsHunterAgent`) וכלי MCP `#74`
- [x] **3.1** יצירת `services/ops_agent_service/agents_deals_il.py` (`<= 135 LOC`) וחיווט ל-`domain_router.py`.
- [x] **3.2** יצירת `services/mcp_server_service/tools_deals_il.py` (`<= 145 LOC`) ו-`tools_registry_deals.py` (`<= 80 LOC`), וצירוף ל-`tools_registry.py` (`73 -> 74`).
  - **אימות:** `cmd /c uvx ruff check services/ops_agent_service/ services/mcp_server_service/`

## 4. פקודת `/deals` בטלגרם, Scheduler ו-Dockerfiles
- [x] **4.1** יצירת `services/notification_service/services/deals_commands.py` (`<= 155 LOC`) עם `try/except` מלא, וחיווט `/deals` ב-`command_router.py` (`<= 200 LOC`).
- [x] **4.2** יצירת `services/scheduler_service/deals_watch_job.py` (`<= 120 LOC`) ועדכון ה-`Dockerfile` של `notification_service` ו-`mcp_server_service`.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/ services/scheduler_service/`

## 5. בדיקות, Evals ואימות שערים מלא
- [x] **5.1** יצירת `tests/test_israel_deals_hunter.py` (`<= 195 LOC`), עדכון ספירת כלי ה-MCP (`73 -> 74`), והוספת תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.
- [x] **5.2** הרצת כל שערי האימות מה-`AGENTS.md`:
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c docker compose config -q`
  - `openspec validate --all --strict`

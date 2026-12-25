# Proposal — `israel-deals-hunter` (Phase 32 — Retail Deals & Price-Drop Alerts)

## Why
נכון ל-Phase 31, ל-`services/israel_lifeops_service/prices_il.py` יש השוואת סל סופרמרקטים בלבד (רמי לוי, אושר עד, שופרסל וכו'), אך אין בפרויקט סוכן או פקודת טלגרם לחיפוש מבצעים והשוואת מחירי מוצרי צריכה ואלקטרוניקה בחנויות הישראליות המובילות (**KSP**, **Ivory**, **Bug**, **LastPrice**, **Zap**) ובאתרים בינלאומיים (**Amazon**, **AliExpress**) עם המרה אוטומטית לשקלים (`₪`) והתראות ירידת מחיר.

מטרת השינוי (**`israel-deals-hunter` — סוכן `#37` `IsraelDealsHunterAgent` + כלי MCP `#74` `il_deals_hunter` + פקודת `/deals` בטלגרם**) היא לספק השוואת מחירים מאובטחת (Read-Only), סינון תוצאות לא קשורות (כגון אביזרים זולים), המרת מטבע `USD/EUR → ILS` (עם ציון הערכת מע"מ מעל `75$`), ורשימת מעקב ירידות מחיר (`Price Watchlist`) השולחת התראות בזמן אמת לטלגרם.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_deals_il.py` (`<= 120 LOC`) עבור `DealOffer`, `DealsSearchRequest`, `DealsSearchResponse`, `PriceWatchCreateRequest` ו-`PriceWatchRecord`.
  - הוספת נושא Kafka `TOPIC_IL_DEALS_PRICE_DROP = "il.deals.price_drop"` ל-`shared/events_topics.py`.
  - רישום `il_deals_hunter` ב-`shared/rbac_matrix.py` (`viewer` לקריאה `search_deals` / `list_watches`; `developer`/`admin` ל-`add_watch` / `remove_watch`).
- **מנוע סריקה, המרת מטבע ו-Watchlist (`services/israel_lifeops_service/`):**
  - יצירת `services/israel_lifeops_service/deals_il.py` (`<= 185 LOC`): חיפוש Read-Only ממוקד בדומיינים מורשים בלבד (`ksp.co.il`, `ivory.co.il`, `bug.co.il`, `lastprice.co.il`, `zap.co.il`, `amazon.com`, `aliexpress.com`), המרת `USD/EUR → ILS`, אינדיקטור מע"מ ישראלי (`> $75`), סינון רעש (אביזרים), עטיפת `<untrusted_data>` ו-`offline_fallback` דטרמיניסטי.
  - יצירת `services/israel_lifeops_service/deals_watchlist.py` (`<= 145 LOC`): ניהול רשימת מעקב (`SQLite`/DB עם אתחול אוטומטי ובידוד `tenant_id`).
  - חשיפת נקודות קצה `POST /api/v1/il/deals/search`, `POST/GET/DELETE /api/v1/il/deals/watches` ב-`services/israel_lifeops_service/main.py`.
- **סוכן `#37`, כלי MCP `#74`, פקודת `/deals` ו-Cron התראות:**
  - יצירת `services/ops_agent_service/agents_deals_il.py` (`<= 135 LOC`, סוכן `#37` `IsraelDealsHunterAgent`) וחיווט ל-`domain_router.py`.
  - יצירת `services/mcp_server_service/tools_deals_il.py` (`<= 145 LOC`) ו-`tools_registry_deals.py` (`<= 80 LOC`), וצירוף ל-`tools_registry.py` (`73 -> 74`).
  - יצירת `services/notification_service/services/deals_commands.py` (`<= 155 LOC`) עבור `/deals <מוצר>`, `/deals watch <מוצר> <מחיר_יעד>`, `/deals list`, `/deals unwatch <id>` עם `try/except` מלא וחיווט ב-`command_router.py` (כולל עדכון `Dockerfile`).
  - יצירת `services/scheduler_service/deals_watch_job.py` (`<= 120 LOC`) הסורק את ה-Watchlist ומפרסם `il.deals.price_drop` כשמחיר יורד מתחת ליעד או ב-`>= 10%`.

## Capabilities
### New Capabilities
- `israel-deals-hunter`: חיפוש והשוואת מבצעים חיה (Read-Only) ב-KSP, Ivory, Bug, LastPrice, Zap, Amazon ו-AliExpress עם המרה ל-`₪`, סוכן `#37`, כלי MCP `#74`, פקודת `/deals` בטלגרם והתראות ירידת מחיר מתוזמנות.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- **אין רכישה אוטומטית (Zero Auto-Checkout):** המערכת היא Read-Only ומחזירה קישורים מאומתים לדומיינים מורשים בלבד.
- אין לאפשר קישורים מדומיינים שאינם ברשימת ה-Allowlist או תוכן חיצוני לא עטוף ב-`<untrusted_data>`.
- אין לפגוע בפונקציונליות הקיימת של `/il prices` (השוואת סופרמרקטים).

## Impact
- **שירותים מושפעים:** `shared/`, `services/israel_lifeops_service/`, `services/ops_agent_service/`, `services/mcp_server_service/`, `services/notification_service/`, `services/scheduler_service/`.
- **בדיקות והערכות:** `tests/test_israel_deals_hunter.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.

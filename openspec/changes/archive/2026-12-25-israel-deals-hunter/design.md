# Design — `israel-deals-hunter` (Phase 32)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /deals <query> | /deals watch <query> <₪>]  /  [OpsSupervisor -> IsraelDealsHunterAgent #37]
        │
        ▼
[deals_commands.py] ──► [MCP Tool #74: il_deals_hunter] ──► [israel_lifeops_service (:8013)]
                                                               ├── deals_il.py (KSP/Ivory/Bug/LastPrice/Zap + Amazon/AliExpress)
                                                               │     ├── Domain Allowlist + <untrusted_data>
                                                               │     └── FX USD/EUR -> ILS + VAT >$75 Flag
                                                               └── deals_watchlist.py (SQLite/PG, tenant-isolated)
                                                                         ▲
[scheduler_service: deals_watch_job.py] ─────────────────────────────────┘
        │ (price <= target_ils)
        ▼
[Kafka: il.deals.price_drop] ──► [notification_service] ──► [Telegram Alert + Direct Store Link]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_deals_il.py` | חדש | `~115 LOC` | סכמות Pydantic: `DealOffer`, `DealsSearchRequest`, `DealsSearchResponse`, `PriceWatchCreateRequest`, `PriceWatchRecord` |
| `shared/events_topics.py` | עדכון | `<= 175 LOC` | הוספת `TOPIC_IL_DEALS_PRICE_DROP = "il.deals.price_drop"` ל-`ALL_TOPICS` |
| `shared/rbac_matrix.py` | עדכון | `<= 200 LOC` | רישום `il_deals_hunter` (`viewer` לקריאה, `developer`/`admin` לניהול Watchlist) |
| `services/israel_lifeops_service/deals_il.py` | חדש | `~180 LOC` | מנוע חיפוש חנויות (KSP, Ivory, Bug, LastPrice, Zap, Amazon, AliExpress), המרת `₪`, דגל מע"מ `>$75`, Allowlist ו-`offline_fallback` |
| `services/israel_lifeops_service/deals_watchlist.py` | חדש | `~140 LOC` | ניהול רשימת מעקב ירידות מחיר פר-`tenant_id` עם יצירת טבלה אוטומטית |
| `services/israel_lifeops_service/main.py` | עדכון | `<= 145 LOC` | חשיפת `POST /api/v1/il/deals/search` ו-`/api/v1/il/deals/watches` |
| `services/ops_agent_service/agents_deals_il.py` | חדש | `~130 LOC` | סוכן `#37` (`IsraelDealsHunterAgent`) עם מילות מפתח HE/EN |
| `services/ops_agent_service/domain_router.py` | עדכון | `<= 200 LOC` | חיווט `IsraelDealsHunterAgent` לדומיין `israel_lifeops` |
| `services/mcp_server_service/tools_deals_il.py` | חדש | `~140 LOC` | מימוש MCP Tool `#74` (`search_deals`, `add_watch`, `list_watches`, `remove_watch`) |
| `services/mcp_server_service/tools_registry_deals.py` | חדש | `~75 LOC` | הגדרת סכמת `il_deals_hunter` וצירוף ל-`tools_registry.py` (`73 -> 74`) |
| `services/notification_service/services/deals_commands.py` | חדש | `~155 LOC` | פקודות `/deals`, `/deals watch`, `/deals list`, `/deals unwatch` עם `try/except` מלא |
| `services/notification_service/services/command_router.py` | עדכון | `<= 200 LOC` | חיווט `/deals` והוספת `DEALS_HELP_LINE` (עם פיצול help אם נדרש לשמירת `<=200 LOC`) |
| `services/scheduler_service/deals_watch_job.py` | חדש | `~115 LOC` | עבודת Cron לבדיקת Watchlist ופרסום `il.deals.price_drop` |
| `services/{notification,mcp_server}_service/Dockerfile` | עדכון | Dockerfile | העתקת מודולי `deals_il` / `tools_deals_il` למניעת `ModuleNotFoundError` ב-K8s |
| `tests/test_israel_deals_hunter.py` | חדש | `~195 LOC` | בדיקות חיפוש, המרת מטבע/מע"מ, חסימת דומיינים, Watchlist, MCP `#74` ופקודת `/deals` |

## אבטחה, Guardrails ו-Observability
- **Read-Only & Zero Auto-Purchase:** כל התגובות מסומנות `read_only=True`, `auto_purchase=False`.
- **Strict Store Domain Allowlist:** רק קישורי `https://` מהדומיינים `ksp.co.il`, `ivory.co.il`, `bug.co.il`, `lastprice.co.il`, `zap.co.il`, `amazon.com`, `aliexpress.com` (ותת-דומיינים חוקיים שלהם).
- **Indirect Prompt Injection Defense:** כל כותרת/תיאור מוצר חיצוני עטוף ב-`<untrusted_data source="il_deals">`.
- **אפס שינויים ב-`app/`:** המונולית המורשת נשמרת ללא עריכות.

# Design — `israel-deals-hunter-v2` (Phase 33)

## ארכיטקטורה וזרימת נתונים
```text
[Telegram: /deals history|compare|import|hot  OR  Product Photo / Store URL]
        │
        ▼
[deals_v2_commands.py + multimodal.py] ──► [MCP Tool #75: il_deals_intelligence]
        │                                            │
        ▼                                            ▼
[sendPhoto (PNG Chart) / RTL Card] ◄── [israel_lifeops_service (:8013)]
                                         ├── deals_history.py (30d SQLite/PG + Fake-Discount + PNG)
                                         ├── deals_intelligence.py (Compare A vs B, 18% VAT Import, Link-to-Deals, Hot Deals)
                                         └── deals_il.py (18% VAT update + auto-record history snapshots)
                                                       ▲
[scheduler_service: deals_hot_job.py] ─────────────────┘
        │ (daily hot deals / back-in-stock)
        ▼
[Kafka: il.deals.hot.digest] ──► [notification_service] ──► [Telegram Digest]
```

## מיפוי קבצים ותקרת `<= 200 LOC`
| קובץ | פעולה | תקרת שורות צפויה | אחריות |
| :--- | :--- | :--- | :--- |
| `shared/schemas_deals_v2.py` | חדש | `~135 LOC` | סכמות `PriceHistoryPoint`, `PriceHistorySummary`, `DealsCompareRequest/Response`, `ImportCostEstimate`, `HotDealItem`, `LinkExtractResult` |
| `shared/events_topics.py` | עדכון | `<= 180 LOC` | הוספת `TOPIC_IL_DEALS_HOT_DIGEST = "il.deals.hot.digest"` ל-`ALL_TOPICS` |
| `shared/rbac_matrix.py` | עדכון | `<= 200 LOC` | רישום `il_deals_intelligence` (`viewer` לקריאה) |
| `services/israel_lifeops_service/deals_history.py` | חדש | `~160 LOC` | טבלת `deals_price_history` פר-`tenant_id`, ציון אמיתיות מבצע, ורינדור גרף PNG בזיכרון |
| `services/israel_lifeops_service/deals_intelligence.py` | חדש | `~180 LOC` | `compare_products`, `calculate_import_cost` (`18%` מע"מ מעל `$75`), `extract_product_from_url`, `fetch_hot_deals` |
| `services/israel_lifeops_service/deals_il.py` | עדכון | `<= 200 LOC` | עדכון שיעור מע"מ ישראלי ל-`18%` ושמירת snapshot אוטומטי ב-`deals_history` |
| `services/israel_lifeops_service/main.py` | עדכון | `<= 180 LOC` | חשיפת `/api/v1/il/deals/{history,compare,import,hot,from-url}` |
| `services/mcp_server_service/tools_deals_v2.py` | חדש | `~150 LOC` | מימוש MCP Tool `#75` (`il_deals_intelligence`) |
| `services/mcp_server_service/tools_registry_deals_v2.py` | חדש | `~80 LOC` | רישום סכמת `#75` וצירוף ב-`tools_registry.py` (`74 -> 75`) |
| `services/notification_service/services/deals_v2_commands.py` | חדש | `~170 LOC` | תתי-פקודות `/deals history|compare|import|hot`, שליחת גרף `sendPhoto` ו-`Link-to-Deals` / `Photo-to-Deals` |
| `services/notification_service/services/deals_commands.py` | עדכון | `<= 175 LOC` | הפניה ל-`deals_v2_commands.py` לתתי-הפקודות החדשות + עדכון `DEALS_HELP_LINE` |
| `services/notification_service/services/deals_ui.py` | עדכון | `<= 185 LOC` | עדכון תצוגת מע"מ ל-`18%` וכרטיסי עיצוב ל-`history`/`compare`/`import`/`hot` |
| `services/scheduler_service/deals_hot_job.py` | חדש | `~110 LOC` | בריף מבצעים חמים יומי ובדיקת "חזר למלאי" דרך `il.deals.hot.digest` |
| `services/{israel_lifeops,notification,mcp_server}_service/Dockerfile` | עדכון | Dockerfile | העתקת `deals_history.py`, `deals_intelligence.py`, `tools_deals_v2.py`, `deals_v2_commands.py` |
| `tests/test_israel_deals_v2.py` | חדש | `~195 LOC` | בדיקות היסטוריה/PNG, Photo/Link-to-Deals, Compare, מע"מ `18%` (`<=$75` ו-`>$75`), Hot Deals ו-MCP `#75` |

## אבטחה, Guardrails ו-Observability
- **Read-Only & Zero Auto-Purchase:** כל הפעולות מסומנות `read_only=True`, `auto_purchase=False`.
- **SSRF & Domain Allowlist Guard:** `extract_product_from_url` חוסם מיד כל URL שאינו עובר `is_allowed_deal_url` (מונע SSRF לרשת פנימית או דומיינים זדוניים).
- **Indirect Prompt Injection Defense:** כל טקסט חיצוני מתמונות, קישורים או עמודי Hot Deals עטוף ב-`<untrusted_data source="il_deals_v2">`.
- **אפס שינויים ב-`app/`:** המונולית המורשת נותרת ללא עריכות.

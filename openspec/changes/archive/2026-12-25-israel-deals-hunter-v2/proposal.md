# Proposal — `israel-deals-hunter-v2` (Phase 33 — Shopping Intelligence Suite)

## Why
לאחר השלמת `israel-deals-hunter` (סוכן `#37`, כלי MCP `#74`, שליפת מחירים חיים ב-₪0 מ-`Zap`/`Ivory`/`Bug`/`LastPrice`, ופקודות `/deals` בטלגרם), חסרות עדיין 5 יכולות קנייה חכמות שהופכות את הבוט לצייד מבצעים ועוזר רכישה שלם:
1. **היסטוריית מחירים וזיהוי "מבצעים מזויפים"** (`/deals history <מוצר>` + גרף PNG לטלגרם) כדי לדעת אם המחיר היום באמת נמוך מהממוצע ב-30 הימים האחרונים.
2. **השוואה מצילום מוצר או קישור חנות** (`Photo-to-Deals` / `Link-to-Deals`) — שליחת תמונה/ברקוד או לינק מ-KSP/Ivory/Amazon בטלגרם שולפת אוטומטית את שם הדגם ומשווה מול כל שאר החנויות.
3. **השוואת "מה עדיף לקנות?"** (`/deals compare <מוצר א> vs <מוצר ב>`) עם מחירים חיים + המלצת תמורה לשקל.
4. **מחשבון ייבוא אמת עם מע"מ 18% עדכני** (`/deals import <מוצר> [מחיר_$]`) המשווה עלות סופית עד הבית מחו"ל (מעל `$75` כולל `18%` מע"מ + משלוח) מול קנייה בארץ, ותיקון שיעור המע"מ הקיים ב-`deals_il.py`/`deals_ui.py` מ-`17%` ל-`18%`.
5. **צייד מבצעים חמים יומי והתראות חזרה למלאי** (`/deals hot [קטגוריה]` + בריף מתוזמן דרך Kafka).

מטרת השינוי (**`israel-deals-hunter-v2` — כלי MCP `#75` `il_deals_intelligence`, `74 -> 75`**) היא להרחיב את `israel_lifeops_service`, `notification_service` ו-`scheduler_service` בחמש היכולות הללו בצורה מודולרית (`<= 200 LOC` לכל קובץ), ב-₪0 עלות, ובתאימות מלאה ל-Read-Only ו-`<untrusted_data>`.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_deals_v2.py` (`<= 140 LOC`) עבור `PriceHistoryPoint`, `PriceHistorySummary`, `DealsCompareRequest`, `DealsCompareResponse`, `ImportCostEstimate`, `HotDealItem` ו-`LinkExtractResult`.
  - הוספת נושא Kafka `TOPIC_IL_DEALS_HOT_DIGEST = "il.deals.hot.digest"` ל-`shared/events_topics.py`.
  - רישום כלי MCP `#75` (`il_deals_intelligence`) ב-`shared/rbac_matrix.py`.
- **שכבת Shopping Intelligence ב-`services/israel_lifeops_service/`:**
  - יצירת `deals_history.py` (`<= 165 LOC`): שמירת צילומי מחיר היסטוריים ב-DB (פר-`tenant_id`, אתחול טבלה אוטומטי), חישוב מינימום/ממוצע 30 יום, ציון אמיתיות מבצע (`historic_low` / `good_deal` / `normal` / `inflated`), והפקת גרף PNG בזיכרון (`Pillow`/`matplotlib` ללא קבצים זמניים).
  - יצירת `deals_intelligence.py` (`<= 185 LOC`): השוואת `compare` (`A vs B`), מחשבון ייבוא ישראלי (`18%` מע"מ מעל `$75` + משלוח + השוואה מול מחיר זול בארץ), חילוץ דגם מקישור חנות (`Link-to-Deals`), ומנוע `hot_deals` לפי קטגוריה + בדיקת מלאי.
  - עדכון `deals_il.py` ו-`deals_ui.py`: עדכון שיעור המע"מ הישראלי מ-`17%` ל-`18%` ותיעוד snapshot היסטורי אוטומטי בסריקות חיות.
- **כלי MCP `#75`, פקודות טלגרם v2 ו-Photo/Link Auto-Trigger:**
  - יצירת `services/mcp_server_service/tools_deals_v2.py` (`<= 155 LOC`) ו-`tools_registry_deals_v2.py` (`<= 85 LOC`), וצירוף ל-`tools_registry.py` (`74 -> 75`).
  - יצירת `services/notification_service/services/deals_v2_commands.py` (`<= 175 LOC`) עבור `/deals history`, `/deals compare`, `/deals import`, `/deals hot`, שליחת גרף מחיר ב-`sendPhoto`, וזיהוי אוטומטי של קישור חנות או תמונת מוצר (`Photo-to-Deals` דרך `multimodal.py`).
  - יצירת `services/scheduler_service/deals_hot_job.py` (`<= 115 LOC`) לבריף מבצעים חמים יומי ובדיקת "חזר למלאי" (`il.deals.hot.digest`).

## Capabilities
### New Capabilities
- `israel-deals-hunter-v2`: היסטוריית מחירים וזיהוי מבצע מזויף עם גרף PNG, השוואת מחירים מצילום מוצר או קישור חנות, השוואת `A vs B`, מחשבון ייבוא מעודכן ל-`18%` מע"מ, וצייד מבצעים חמים יומי דרך MCP `#75` ופקודות `/deals` בטלגרם.

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- **אין רכישה אוטומטית (Zero Auto-Checkout):** כל היכולות הן Read-Only ומחזירות קישורים מדומיינים מורשים בלבד.
- אין שימוש ב-API בתשלום לצורך שליפת מחירים או גרפים.
- אין לשבור חוזים קיימים של `/deals <מוצר>`, `/deals watch|list|unwatch`, `/il prices` או כלי MCP `#1–#74`.

## Impact
- **שירותים מושפעים:** `shared/`, `services/israel_lifeops_service/`, `services/mcp_server_service/`, `services/notification_service/`, `services/scheduler_service/`.
- **בדיקות והערכות:** `tests/test_israel_deals_v2.py` (`<= 195 LOC`) + תרחישי Eval דטרמיניסטיים ב-`evals/datasets/`.

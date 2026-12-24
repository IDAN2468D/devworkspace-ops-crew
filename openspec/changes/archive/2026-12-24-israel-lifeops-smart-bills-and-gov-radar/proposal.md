# Proposal — `israel-lifeops-smart-bills-and-gov-radar`

## Why
ב-Phase 23 הוקם `israel_lifeops_service` (`:8013`) למידע יומיומי בישראל (תחבורה ציבורית GTFS, מעקב חבילות, מסעדות Ontopo והשוואת מחירי סופר), אך עד כה אף פיצ'ר OpenSpec לא הרחיב אותו לניהול פרואקטיבי של **חשבונות משק בית וחידושים ממשלתיים/עירוניים בישראל** (ארנונה, חשמל, מים, ביטוח/טסט רכב, דרכון, רישיון נהיגה).
בפועל, חשבונות חריגים (למשל קפיצה פתאומית בחשבון מים או חשמל עקב נזילה או חיוב שגוי) או תאריכי חידוש מתקרבים מתפספסים בין מסמכים ומיילים עד שמגיע קנס או ניתוק.
מטרת השינוי היא להוסיף **Israel LifeOps Smart Bills & Gov Radar** — מנוע זיהוי חריגות (`> 25%` מעל ממוצע תלת-חודשי), מעקב מועדי חידוש מדורגים (`30/14/7/1` ימים), הפקת טיוטות פנייה/ערעור בעברית תחת שער **HITL**, פקודת `/bills` בטלגרם, וכלי **MCP #65 (`israel_lifeops_radar`)**.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_israel_bills.py` (`<= 95 LOC`) עבור `ILBillRecord`, `ILRenewalItem`, `ILBillAnomalyReport`, `ILRadarSummaryResponse`, `ILDisputeDraftRequest`, `ILDisputeDraftResponse`.
  - הוספת `TOPIC_IL_BILL_ANOMALY_DETECTED = "il.lifeops.bill.anomaly"` ו-`TOPIC_IL_RENEWAL_ALERT = "il.lifeops.renewal.alert"` ל-`shared/events_topics.py`.
  - רישום `israel_lifeops_radar` ב-`shared/rbac_matrix.py` (`operator`/`developer`/`admin` לקריאת רדאר ואינג'סט; פעולת יצירת טיוטת פנייה עוברת דרך `hitl_service`).
- **מנוע רדאר חשבונות וחידושים (`services/israel_lifeops_service/`):**
  - יצירת `services/israel_lifeops_service/bills_radar.py` (`<= 175 LOC`) הכולל:
    - נירמול ספקים ישראליים (`arnona`, `electricity`, `water`, `car_insurance`, `car_test`, `passport`, `drivers_license`).
    - זיהוי חריגת סכום (`> 25%` מעל ממוצע 3 תקופות קודמות) עם מניעת כפילויות לפי `bill_sha256`.
    - חישוב חלון התרעה לחידושים (`ok | upcoming_30d | urgent_7d | overdue`).
    - יצירת טיוטת פנייה/ערעור בעברית (Read-Only Draft — ללא שליחה אוטומטית; מחזיר `hitl_required: true`).
    - מיסוך PII קשיח (מספר ת"ז, מספר חשבון/אשראי, מספר רישוי מלא) לפני פרסום ל-Kafka או העברה ל-LLM.
  - חשיפת 3 נקודות קצה חדשות ב-`services/israel_lifeops_service/main.py` (`<= 160 LOC`):
    - `POST /api/v1/il/bills/ingest`
    - `GET /api/v1/il/bills/radar`
    - `POST /api/v1/il/bills/draft-dispute`
- **טלגרם + כלי MCP #65 (`services/notification_service/`, `services/mcp_server_service/`):**
  - יצירת `services/notification_service/services/bills_commands.py` (`<= 115 LOC`) עבור פקודת `/bills` ועיצוב התראות חריגה/חידוש בעברית.
  - יצירת `services/mcp_server_service/tools_israel_bills_radar.py` (`<= 115 LOC`) ורישום כלי MCP #65 (`israel_lifeops_radar`) ב-`services/mcp_server_service/tools_registry_phase27.py` (`<= 85 LOC`).

## Capabilities
### New Capabilities
- `israel-lifeops-smart-bills-and-gov-radar`: מעקב חכם אחר חשבונות ישראליים וחידושים ממשלתיים/עירוניים, זיהוי חריגות (`> 25%` מעל ממוצע 3 תקופות), התראות מדורגות, טיוטות ערעור/פנייה בעברית בשער HITL, פקודת `/bills` בטלגרם, וכלי MCP #65 (`israel_lifeops_radar`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין התחברות אוטומטית לפורטלים ממשלתיים (`gov.il`, חברת החשמל, תאגידי מים) ואין ביצוע תשלומים או שליחת מיילים/טפסים ללא אישור HITL מפורש.
- אין שמירת מספרי ת"ז, מספרי כרטיס אשראי או פרטי חשבון בנק גולמיים ב-Kafka או בלוגים.

## Impact
- **שירותים מושפעים:** `shared/`, `services/israel_lifeops_service/`, `services/notification_service/`, `services/mcp_server_service/`.
- **בדיקות והערכות:** הוספת `tests/test_israel_bills_radar.py` (`<= 185 LOC`) ותרחישי Eval דטרמיניסטיים ב-`evals/`.

# Proposal — `smart-receipt-to-budget-sync`

## Why
ב-Phase 20 הוקם `document_ingestion_service` שמפענח קבלות ב-OCR ושומר אותן ב-PostgreSQL תוך פרסום `doc.ingested`, וב-Phase 9 הוקם `ExpenseAndCashflowAnalystAgent` לניתוח הוצאות, וב-Phase 23 הוקם `israel_lifeops_service` (`prices_il.py`) להשוואת מחירים בישראל.
כיום השירותים האלו אינם מחוברים בצינור אוטומטי אחד: קבלה שנקלטת בטלגרם נשמרת כמסמך, אך אינה מסווגת אוטומטית לקטגוריית תקציב חודשית (`groceries`, `fuel`, `dining`, `tech`, `other`), אינה מחושבת מול תקרת התקציב של החודש, ואינה מתריעה בזמן אמת על חריגה.
מטרת השינוי היא לחבר אותם לצינור **Receipt-to-Budget Sync** אוטומטי (Read-Only + רישום הוצאות מאומת), כולל פקודת `/budget [month]` בטלגרם וכלי MCP #62 (`receipt_budget_sync`).

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_receipt_budget.py` (`<= 85 LOC`) עבור `ReceiptBudgetEntry`, `CategoryBudgetRule`, `BudgetThresholdAlert`, `MonthlyBudgetSummary`.
  - הוספת `TOPIC_RECEIPT_BUDGET_SYNCED = "receipt.budget.synced"` ל-`shared/events_topics.py`.
  - רישום `receipt_budget_sync` ב-`shared/rbac_matrix.py` (`operator`/`developer`/`admin` לקריאת סיכום וסנכרון Read-Only).
- **מסווג ומחשב תקציב (`services/document_ingestion_service/`):**
  - יצירת `services/document_ingestion_service/budget_sync.py` (`<= 160 LOC`) המסווג קבלה לקטגוריה לפי שם בית העסק (עברית/אנגלית), מחשב מצטבר חודשי (`ILS`), מונע כפילויות לפי `doc_sha256`, ומזהה חריגה מסף אזהרה (`80%`) או חריגת תקרה (`100%`).
  - הוספת נקודת קצה `GET /documents/budget/summary` ב-`services/document_ingestion_service/main.py` (`<= 200 LOC`).
- **טלגרם + כלי MCP #62 (`services/notification_service/`, `services/mcp_server_service/`):**
  - יצירת `services/notification_service/services/budget_commands.py` (`<= 115 LOC`) לפקודת `/budget [YYYY-MM]` והתראות חריגת תקציב.
  - יצירת `services/mcp_server_service/tools_receipt_budget.py` (`<= 95 LOC`) ורישום ב-`tools_registry_phase26.py`.

## Capabilities
### New Capabilities
- `smart-receipt-to-budget-sync`: סיווג אוטומטי של קבלות OCR לקטגוריות תקציב חודשי (`ILS`), מניעת כפילות לפי `doc_sha256`, התראות חריגת סף (`80%`/`100%`), אירוע Kafka `receipt.budget.synced`, פקודת `/budget`, וכלי MCP #62 (`receipt_budget_sync`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין התחברות לחשבונות בנק או ביצוע העברות כספיות — הצינור מעבד אך ורק קבלות שנקלטו ב-`document_ingestion_service`.
- אין שמירת מספרי כרטיס אשראי מלאים או PII גולמי של קבלות ב-Kafka; רק סכום, קטגוריה, בית עסק מנורמל ו-`doc_sha256`.

## Impact
- **שירותים מושפעים:** `shared/`, `services/document_ingestion_service/`, `services/notification_service/`, `services/mcp_server_service/`.
- **בדיקות:** הוספת `tests/test_smart_receipt_budget_sync.py` (`<= 180 LOC`).

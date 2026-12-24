# Design — `smart-receipt-to-budget-sync`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram Receipt Photo -> `document_ingestion_service` (OCR -> `doc.ingested`)
  -> `services/document_ingestion_service/budget_sync.py`
       1) SHA-256 idempotency check (`doc_sha256`)
       2) Hebrew/English merchant -> category classifier (`groceries|fuel|dining|tech|other`)
       3) Monthly ILS cap evaluation (`ok | warning >=80% | exceeded >=100%`)
  -> Publish `TOPIC_RECEIPT_BUDGET_SYNCED` (`receipt.budget.synced`, PII-stripped)
  -> `notification_service` (`/budget [YYYY-MM]` + threshold alert) / MCP #62 (`receipt_budget_sync`)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_receipt_budget.py` | `Create` | מודלי Pydantic v2 לרשומת תקציב, ספים וסיכום חודשי | `<= 85` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_RECEIPT_BUDGET_SYNCED = "receipt.budget.synced"` | `<= 160` |
| `shared/rbac_matrix.py` | `Modify` | רישום `receipt_budget_sync` | `<= 195` |
| `services/document_ingestion_service/budget_sync.py` | `Create` | סיווג קבלות, מניעת כפילות `doc_sha256` וחישוב תקציב | `<= 160` |
| `services/document_ingestion_service/main.py` | `Modify` | חשיפת `GET /documents/budget/summary` | `<= 200` |
| `services/notification_service/services/budget_commands.py` | `Create` | פקודת `/budget` ועיצוב התראת חריגת תקציב | `<= 115` |
| `services/mcp_server_service/tools_receipt_budget.py` | `Create` | כלי MCP #62 `receipt_budget_sync` | `<= 95` |
| `services/mcp_server_service/tools_registry_phase26.py` | `Modify` | רישום `receipt_budget_sync` | `<= 110` |
| `tests/test_smart_receipt_budget_sync.py` | `Create` | בדיקות סיווג, כפילות, ספי `80%`/`100%` ו-MCP #62 | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **PII & PAN Stripping:** מספרי כרטיס אשראי (4 ספרות/מלאים) ומספרי זהות נמחקים לפני שמירה או פרסום ל-Kafka.
- **Indirect Prompt Injection Defense:** טקסט OCR חיצוני נעטף ב-`<untrusted_data>` בכל העברה לסוכן.
- **Tenant Isolation:** כל שאילתת סיכום תקציב מסוננת לפי `tenant_id`.

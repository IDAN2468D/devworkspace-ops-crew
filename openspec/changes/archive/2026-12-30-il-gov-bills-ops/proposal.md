# Proposal: Phase 42 — Israeli Bureaucracy, Bills & Appeals Ops (`il-gov-bills-ops`)

## למה השינוי נחוץ?
לאחר Phase 41 (`mcp-meta-broker`), פלטפורמת `devworkspace-ops-crew` מריצה `87` כלי MCP ו-`48` סוכנים. למרות ש-Phase 27 הוסיף מכ"ם בסיסי (`israel_lifeops_radar`, MCP `#65`), עדיין חסר צינור תפעול מלא, חינמי ומקומי לטיפול יומיומי בבירוקרטיה ישראלית — פיענוח חשבונות ודוחות בעברית/אנגלית (ארנונה, חשמל, מים, גז, דוחות תנועה/חניה, ביטוח לאומי, רשות המסים, ביטוח רכב, טסט, דרכון, רישיון נהיגה), זיהוי חריגות חיוב (`>= 25%` מעל הממוצע ההיסטורי), התראות חידוש מדורגות (`30 / 14 / 3` ימים), וניסוח ושליחה מבוקרי-HITL של ערעורים ופניות.

Phase 42 מוסיף את **MCP Tool `#88` (`il_gov_bills_ops`)**, **Agent `#49` (`IsraelBillsAppealsAgent`, דומיין `il_bills_ops`)**, ופקודת טלגרם **`/bills`** — ב-**100% חינם ולוקאלי** (SQLite מקומי + Mock דטרמיניסטי ל-CI, אפס APIs בתשלום).

## מה כולל השינוי?
1. **פיענוח, חישוב חריגות והתראות חידוש (100% מקומי ודטרמיניסטי):**
   - פיענוח טקסט חשבונות ודוחות (`doc_text` עד `MAX_DOC_BYTES = 32768`) עם חילוץ `provider`, `category`, `amount`, `currency`, `due_date`, `reference_number`, ו-`period`.
   - מיסוך PII ישראלי (`[REDACTED_IL_ID]`, `[REDACTED_CARD]`, `[REDACTED_BANK_ACCOUNT]`, טלפון, מייל) ועיטוף טקסט גולמי בתג `<untrusted_data source="il_bill_doc">`.
   - זיהוי חריגות חיוב (`ANOMALY_SPIKE_PCT = 25.0%` מעל ממוצע `historical_amounts`) וזיהוי חיובים כפולים (אותו ספק + סכום + תאריך/אסמכתא קרובה).
   - דירוג חידושים ומועדי תשלום לפי ספי `(30, 14, 3)` ימים (`ok`, `upcoming_30d`, `warning_14d`, `critical_3d`, `overdue`).
   - ניסוח טיוטת ערעור רשמית בעברית עם הבהרה מפורשת שהמסמך אינו מהווה ייעוץ משפטי.
   - שמירת רשומות מבודדות `tenant_id` ב-SQLite מקומי ללא תלות בשירותי ענן בתשלום.
2. **חסימה מוחלטת של תשלום אוטומטי (`403 IL_BILL_PAYMENT_FORBIDDEN`):**
   - פעולות `pay`, `auto_pay`, `execute_payment`, `payment` נדחות תמיד לפני כל הרצה עם HTTP `403` וקוד `IL_BILL_PAYMENT_FORBIDDEN`. המערכת לעולם אינה מבצעת חיוב או תשלום בפועל.
3. **שער HITL v2 מחמיר לשמירה ולשליחת ערעור:**
   - פעולות קריאה/ניתוח/טיוטה (`summary`, `parse`, `anomalies`, `renewals`, `appeal`) רצות כ-Read-Only (`executed_write=False`).
   - `il_bills_save_record` (`MEDIUM`, תפקיד `operator+`) — שמירת רשומת חשבון/חידוש ב-SQLite מאחורי HITL.
   - `il_bills_send_appeal` (`CRITICAL`, תפקיד `admin` בלבד, `allow_auto_approve=False`, `ttl_seconds=600`, חתימת `AuditLedgerSigner` ו-`dry_run_preview` חובה) — שליחת ערעור/פנייה (סימולציה דטרמיניסטית ב-CI).
4. **MCP `#88`, Agent `#49` ופקודת טלגרם `/bills`:**
   - רישום `il_gov_bills_ops` ב-`TOOL_REGISTRY` (`87 -> 88`).
   - הוספת `IsraelBillsAppealsAgent` (`#49`) ב-`domain_router_phase35.py` תחת דומיין `il_bills_ops`.
   - פקודת `/bills [summary | parse | anomalies | renewals | appeal | save | send]` (כולל כינויים מדור קודם `radar`→`summary` ו-`urgent`→`renewals`) עם כרטיסי HTML מוגני XSS וכפתורי Inline.

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **אין ביצוע תשלומים או הוראות קבע (`pay` / `auto_pay`)** — כל בקשת תשלום נחסמת בקוד `403 IL_BILL_PAYMENT_FORBIDDEN`.
- **אין שימוש ב-API בתשלום** (ללא OCR ענני בתשלום או שירותי סליקה/ממשלה חיצוניים חיים) — אחסון ב-SQLite מקומי ו-Mock דטרמיניסטי ב-CI.
- אין שינוי בחוזים או בבדיקות הקיימות של Phase 27 (`israel_lifeops_radar`, `shared/schemas_israel_bills.py`).
- אין שמירת מספרי ת"ז/אשראי/טלפון גלויים — כל שדה טקסט חופשי ממוסך ונעטף ב-`<untrusted_data>`.
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד בתקרת `<= 200 LOC` (`shared/schemas_phase42_il_bills.py` `<= 145 LOC`).

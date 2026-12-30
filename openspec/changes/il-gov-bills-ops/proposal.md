# Proposal: Phase 42 — Israel Gov, Bills & Appeals Autopilot (`il-gov-bills-ops`)

## למה השינוי נחוץ?
ב-Phase 27 נבנה `israel_lifeops_radar` כרדאר תזכורות כללי, אך עדיין חסר מנוע ייעודי לפענוח חשבונות ישראליים בפועל (ארנונה, חשמל, מים, גז, דוחות תנועה/חניה וביטוחים), זיהוי קפיצות חריגות או חיובים כפולים, וניסוח מכתבי ערעור ופנייה רשמיים בעברית.

Phase 42 מרחיב את שכבת ה-Israel LifeOps ומוסיף את **MCP Tool `#88` (`il_gov_bills_ops`)**, **Agent `#49` (`IsraelBillsAppealsAgent`, דומיין `il_bills_ops`)**, ופקודת טלגרם **`/bills`** — עם פענוח מסמכים תחום, זיהוי חריגות חיוב, מעקב תאריכי חידוש (טסט, ביטוח, רישיון, דרכון), ניסוח ערעור רשמי ו-`HITL v2` לכל שליחת פנייה או עדכון רשומה.

## מה כולל השינוי?
1. **מפענח חשבונות ודוחות ישראליים (`il_bills_parser.py`):** פענוח טקסט/PDF/תמונה של חשבון או דוח (`parse_il_bill`) לשדות מובנים (ספק, סכום ב-ILS, תאריך אחרון לתשלום, תקופת חיוב, מספר אסמכתא) עם מיסוך ת"ז/כרטיס אשראי/פרטי בנק (PII Redaction) ועיטוף `<untrusted_data source="il_bill_doc">`.
2. **רדאר חריגות וחידושים (`il_bills_analyzer.py`):**
   - השוואת חשבון נוכחי להיסטוריית ה-tenant וזיהוי קפיצת מחיר חריגה (`>= 25%` ממוצע) או חיוב כפול (`detect_anomalies`).
   - כספת תאריכי חידוש (`list_renewals`: טסט רכב, ביטוח חובה/מקיף, רישיון נהיגה, דרכון) עם התראות מדורגות (`30 / 14 / 3` ימים לפני פקיעה).
3. **ניסוח ערעורים ו-HITL v2 (`tools_il_bills.py` + `handlers_phase42.py`):**
   - `draft_appeal_letter` (Read-Only): ניסוח מכתב ערעור/בקשת ביטול דוח או תיקון חיוב בעברית רשמית, עם ציון ברור שאינו מהווה ייעוץ משפטי.
   - `propose_save_bill` (`MEDIUM`, `operator+`) ו-`propose_send_appeal` (`CRITICAL`, `admin` בלבד, `allow_auto_approve=False`, `ttl_seconds=600`, חתימת `AuditLedgerSigner` ו-`dry_run_preview`).
4. **MCP `#88`, Agent `#49` ופקודת טלגרם `/bills`:**
   - פקודת `/bills [summary | renewals | anomalies | parse | appeal <bill_id>]` עם כרטיסי HTML מוגני XSS וכפתורי Inline (`📄 נסח ערעור`, `📅 חידושים קרובים`).
   - ניתוב טקסט חופשי מ-`domain_router.py` (`il_bills_ops`) ל-`IsraelBillsAppealsAgent` (`#49`).

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **אין ביצוע תשלומים אוטומטיים או הזנת פרטי אשראי/בנק** באתרי ממשלה או עיריות (חסום קשיח).
- אין שמירה של מספרי ת"ז מלאים, מספרי אשראי או חשבונות בנק בטקסט גלוי בלוגים או בטלגרם.
- המערכת אינה מספקת ייעוץ משפטי — טיוטות ערעור מוגדרות כטיוטות עזר לבדיקת ואישור המשתמש בלבד.
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד בתקרת `<= 200 LOC`.

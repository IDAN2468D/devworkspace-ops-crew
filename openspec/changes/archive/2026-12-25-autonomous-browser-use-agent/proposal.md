# Proposal: Phase 38 — Autonomous Browser-Use Agent (`autonomous-browser-use-agent`)

## למה השינוי נחוץ?
לאחר Phase 36–37 (`pc-computer-use-autopilot` ו-`pc-computer-use-vision-v2`), המערכת יודעת לשלוט בעכבר, במקלדת ובחלונות ב-Windows 11, אך משימות מורכבות באתרי אינטרנט כלליים — כמו **השוואת מוצרים ומפרטים בין מספר אתרי קניות**, חיפוש וסינון בעמודים דינמיים, או איסוף נתונים מובנה ממספר אתרים — איטיות ופגיעות כשהן מתבצעות רק באמצעות קליקים על צילומי מסך.

Phase 38 מוסיף סוכן דפדפן אוטונומי מלא (**Agent `#45` — `AutonomousBrowserAgent`** ו-**MCP Tool `#84` — `autonomous_browser_use`**) המבוסס על Playwright DOM Navigation + חילוץ מובנה + שילוב חלק עם Local PC Bridge (`/autopilot`) ועיצוב כרטיסי HTML בטלגרם.

## מה כולל השינוי?
1. **מנוע גלישה אוטונומי תחום (`browser_use_executor.py`):** ניווט ב-Playwright (עם Mock דטרמיניסטי ל-CI/טסטים), חיפוש, סינון וחילוץ מחירים/מפרטים מובנה מעמודי אינטרנט דינמיים תוך שמירה על תקרת `<= 8` צעדים, `<= 3` אתרים למשימה ותקציב זמן `<= 30s`.
2. **השוואת מוצרים ומשימות אתרים כלליות (`/browse` + טקסט חופשי):** פקודת `/browse [compare <מוצר> | <משימה חופשית> | status <run_id>]` וניתוב טקסט חופשי מ-`domain_router.py` להשוואת מוצרים, מחקר אתרים, או שרשור תוצאות למשימת מחשב (למשל כתיבת סיכום ההשוואה ב-Notepad).
3. **Zero-Trust Browser Governance:**
   - גלישה וקריאה (`Read-Only`) כברירת מחדל ללא שינוי מצב.
   - חסימת SSRF (חוסם כתובות פרטיות, `localhost`, `file://`, `http://`) וחסימת `HARD_DENY_WINDOW_TOKENS` (בנקים, תשלומים, מנהלי סיסמאות).
   - עיטוף כל תוכן DOM חיצוני ב-`<untrusted_data source="web_browser">` + מיסוך PII.
   - כל פעולה משנת-מצב בדפדפן (מילוי ושליחת טופס / קליק משנה-מצב) מחייבת **`HITL CRITICAL`** (`allow_auto_approve=False`, `ttl=600s`, `AuditLedgerSigner`).
4. **תצוגת כרטיס השוואה HTML בטלגרם:** פורמט השוואת מוצרים/נתונים נקי ומעוצב ב-`telegram_formatter.py`.

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **אין ביצוע רכישות, הזנת כרטיסי אשראי, או התחברות לחשבונות בנק/סיסמאות** (חסום קשיח).
- אין שמירת קובצי Cookie/סשנים של המשתמש בדיסק ואין עקיפת CAPTCHA או הגנות anti-bot.
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד ב-`<= 200 LOC`.

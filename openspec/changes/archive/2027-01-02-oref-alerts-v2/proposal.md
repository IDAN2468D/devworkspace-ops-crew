# Proposal: Phase 45 — Pikud HaOref Alerts v2 (`oref-alerts-v2`)

## Why
שלב 44 (`openspec/changes/oref-alerts-mcp/`) הקים את התשתית הבסיסית לדגימת התראות פיקוד העורף (`services/oref_alerts_service/` וכלי `MCP` `#90`), אך במצבי חירום אמיתיים נדרשים הבחנה ברורה בין סוגי איום, זמן התגוננות וספירה לאחור חיה, פילוח התראות לפרופילי משפחה/עבודה, העברת אירועים אמינה דרך `Kafka` במקום קריאת `HTTP` ישירה ל-`POST /api/v1/notifications/test`, אינטגרציה לשגרות עבודה ובית חכם, אנליטיקה וביצוע `HITL v2` מקצה לקצה. שלב 45 (`oref-alerts-v2`) משלים את היכולות הללו כשדרוג תואם לאחור מעל שלב 44.

## What Changes

### Pillar 1 — Safety & UX
- **הבחנת קטגוריות איום (`cat`)**: מיפוי והצגה מובחנת של ירי רקטות וטילים, כלי טיס עוין / כטב"ם, רעידת אדמה, חדירת מחבלים, התרעה מקדימה (`pre-alert`) וסיום אירוע (`all-clear` / חזרה לשגרה) בהודעות, במפות ובאירועים.
- **זמן התגוננות (`migun`) וספירה לאחור חיה**: שיוך זמן הגעה למרחב מוגן לכל יישוב והפעלת ספירה לאחור חיה של 10 דקות ב-Telegram באמצעות `editMessageText` עד למועד בטוח ליציאה מהמרחב המוגן.
- **מנגנון Multi-Wave Debounce (`5-10s`)**: איחוד גלי התראות סמוכים לאירוע מלוכד אחד למניעת הצפת הודעות ושמירה על קריאות בזמן לחץ.
- **פרופילי מנויים בעלי שם וכללי עדיפות לשקט**: ניהול פרופילי מנויים לכל `chat_id`/tenant (כגון: בית, עבודה, הורים, ילדים) כולל כללי עדיפות לשעות שקט (`quiet priority rules`) והגדרת סוגי איום עוקפי-שקט.

### Pillar 2 — Cross-Service Integrations
- **אירועי Kafka מובנים** (**מחליף** בהדרגה את הדחיפה הישירה ל-`POST /api/v1/notifications/test`): פרסום `oref.alert.triggered`, `oref.alert.cleared` ו-`oref.poller.degraded` עם fallback מקומי מבוקר כאשר `Kafka` מושבת.
- **שגרת מקלט opt-in ב-`local_pc_bridge` ו-`/macro`**: אפשרות הפעלת שגרת מקלט (השתקת מדיה, השהיית סשן Pomodoro ב-`focus_guard`, והצגת התראת desktop) תחת אישור מפורש (`opt-in`).
- **סיכום התראות ב-`/briefing` (`morning` / `drive`)**: הוספת סיכום התראות לילה והתראות לאורך מסלול הנסיעה למנוע התדריך הקיים (`proactive-morning-drive-briefing-v2`).
- **פאנל חי ב-`web/control-plane/`**: הצגת מצב דוגם פיקוד העורף, התראות פעילות ואירועים אחרונים בזמן אמת מעל זרם ה-SSE הקיים (`command-center-live-sse-hitl`).
- **אינטגרציית Home Assistant / Webhook יוצאת (`opt-in`)**: שליחת payload מובנה ליעדי HTTPS מורשים בלבד עם הגנת SSRF (`HTTPS allowlist`) וניהול סודות/טוקנים דרך משתני סביבה.
- **איתור מקלטים ציבוריים סמוכים ב-`israel_lifeops_service`**: שליפת מידע בקריאה בלבד מול `data.gov.il` עם fallback אופליין דטרמיניסטי בעת חוסר זמינות.

### Pillar 3 — Maps & Analytics
- **כיסוי גיאוגרפי מלא ונתוני `migun`**: הרחבת בסיס הנתונים של אזורי ההתרעה והיישובים בישראל כולל זמני התגוננות.
- **מפות RTL מותאמות איום**: רינדור תוויות יישובים בעברית `RTL` (עם fallback תקין בהיעדר פונט עברי), קידוד צבעים לפי קטגוריית איום, ו-`auto-zoom` ל-bounding box של האזעקה הפעילה.
- **היסטוריית התראות מתמידה ו-`/oref stats`**: שמירה מתמידה ב-`SQLite`/`PostgreSQL` (תחת `Read-Only DB Guard`: שאילתות `SELECT` בלבד, `LIMIT` כפוי ו-`timeout` קשיח), ופקודת `/oref stats` המציגה שעות שיא, שינוי שבועי (`weekly delta`) ותרשים `PNG`.

### Pillar 4 — Hardening
- **ביצוע `HITL v2` מקצה לקצה**: הוספת handler ביצוע עבור `oref_subscribe_city` ו-`oref_unsubscribe_city` שמקורם בכלי `MCP` `#90` (`oref_alerts_ops`).
- **תרגיל ממוקד `/oref test <city>`**: סימולציית Multi-Wave + סיום אירוע (`all-clear`) עבור יישוב נבחר כולל מדידה ודיווח של שיהוי קצה-לקצה (`E2E latency`).
- **ניטור פרואקטיבי של כשל דוגם**: שליחת התראת Telegram פרואקטיבית כאשר מצב הדוגם נשאר `degraded` מעל `60` שניות, עם מנגנון `cooldown` למניעת כפילויות.

## Capabilities

### New Capabilities
- `oref-alerts-v2`: שדרוג מערך התראות פיקוד העורף (Phase 45) — קטגוריות איום (`cat`), זמן התגוננות (`migun`) וספירה לאחור חיה, `debounce`, פרופילי מנויים לפי `chat_id`/tenant, אירועי `Kafka`, שגרות מקלט (`local_pc_bridge`, `/macro`), הרחבת `/briefing` ו-`web/control-plane/`, יציאה מבוקרת ל-Home Assistant/Webhook, איתור מקלטים ציבוריים (`israel_lifeops_service`), מפות `RTL` מתמידות ו-`/oref stats`, ביצוע `HITL v2`, תרגיל `/oref test <city>` והתרעת `degraded > 60s`.

### Modified Capabilities
<!-- לא נרשמות capabilities קיימות כ-delta נפרד; שילובים מול חוזים קיימים (proactive-morning-drive-briefing-v2, smart-routines-context-macros, command-center-live-sse-hitl, pc-focus-guard-and-pomodoro) מוגדרים בתוספת תואמת לאחור תחת specs/oref-alerts-v2/spec.md, וכן כהמשך ישיר לשינוי הפעיל openspec/changes/oref-alerts-mcp/ -->

## Non-Goals / Out of Scope
- **0 שינויים במונוליט המורשת `app/`**: תיקיית `app/` מוקפאת לצורך תאימות לאחור בלבד (`git diff --name-only app/` חייב להישאר ריק).
- **לא תחליף למערכת התרעה מצילת חיים**: ה-feed אינו רשמי; המערכת אינה מחליפה את אפליקציית פיקוד העורף הרשמית או את הצופרים, וכל פלט והתראה יכללו `safety_disclaimer`.
- **אין עקיפת מגבלות מיקום**: לא יתווספו `proxies` או `VPN` עוקפי geo-blocking בקוד המערכת.
- **ללא שבירת חוזים או בדיקות קיימות**: נשמרת תאימות לאחור מלאה לנתיבי `/api/v1/oref/*`, לכלי `MCP` `#90` (`oref_alerts_ops`), לקובצי `tests/` קיימים ולתיקיות Postman.
- **אין סודות ב-Git**: קובצי `.env`, תיקיית `secrets/`, מפתחות API וטוקנים של Home Assistant/Webhook אסורים לשמירה במאגר.
- **תקרת `<= 200` שורות קוד**: כל מודול `Python` חדש (כולל מודולי עזר שיפוצלו עקב הקרבה לתקרה) יעמוד בתקרה של עד 200 שורות קוד (`scripts/check_line_limits.py`).

## Impact
- **שירותי ליבה**: `services/oref_alerts_service/` (דוגם, debounce, סכמות `cat`/`migun`, DB היסטוריה מתמיד, פרסום `Kafka`, ניטור `degraded > 60s`), `services/notification_service/` (ספירה לאחור `editMessageText`, פרופילי מנויים, `/oref stats`, `/oref test <city>`, `/briefing`, `/macro`, מפות `RTL`, Webhook/HA אופציונלי).
- **אינטגרציות חוצות-שירותים**: `services/hitl_service/` (handler ביצוע ל-`oref_subscribe_city`/`oref_unsubscribe_city`), `services/local_pc_bridge/` (שגרת מקלט opt-in והשהיית `focus_guard`), `services/israel_lifeops_service/` (איתור מקלטים ציבוריים `data.gov.il` + fallback), `services/api_gateway/` ו-`web/control-plane/` (פאנל SSE חי), `services/mcp_server_service/` (תאימות והרחבה לא-שוברת ל-`#90`).
- **סכמות משותפות, נתונים ותשתיות**: `shared/` (טופיקי `Kafka`, סכמות `v2`, מאגר אזורי התרעה ו-`migun`), `infra/` (משתני סביבה opt-in ומדיניות רשת), `tests/` ו-`evals/` (בדיקות יחידה ודטרמיניסטיות ללא תלות ברשת חיצונית).
- **אבטחה ו-Governance**: עיטוף `<untrusted_data source="oref_alerts">`, הגנת SSRF עם `HTTPS allowlist` ל-Home Assistant/Webhook ול-`data.gov.il`, `Read-Only DB Guard` (`SELECT` + `LIMIT` + `timeout`), `RBAC` ו-`HITL v2` לפעולות משנות-מצב, מיסוך PII/סודות ו-`safety_disclaimer` קבוע.

# Proposal

## Why

לאחר השלמת `oref-alerts-mcp` (Phase 44) ו-`oref-alerts-v2` (Phase 45), המערכת כבר מספקת דגימה חיה, סיווג איומים, ספירה לאחור בטלגרם, `debounce`, פרופילים, `Kafka`, מפות `RTL`, היסטוריה ו-`HITL v2` — אך חסרים עדיין חיבורים מעשיים לרגע ההתרעה עצמו (מציאת מקלט וניווט מהיר, צ'ק-אין משפחתי, הכרזה קולית וחלון ספירה לאחור אמיתי ב-Windows), הגנה על שגרה ונסיעות (`נתב"ג` ופגישות פעילות), ויכולות דשבורד מתקדמות (`Heatmap` אינטראקטיבי, כרטיסי הנחיות `Offline` ומצב `Replay`). `oref-alerts-v3` (Phase 47) מאחד את השכבה המבצעית והאינטראקטיבית מעל התשתית הקיימת מבלי לשבור אף חוזה `Phase 44`/`45`.

## What Changes

- **מקלטים וניווט ישיר בטלגרם**: הוספת פקודת `/oref shelter [city]`, כפתור `מקלט קרוב` בהתראות פעילות, וקישורי ניווט מאובטחים (Google Maps / Waze) מעל `GET /api/v1/lifeops/shelters` הקיים.
- **צ'ק-אין משפחתי ("אני בטוח")**: סשן צ'ק-אין מקושר להתראה (`POST/GET /api/v1/oref/checkins`), כפתורי `אני בממ"ד` / `אני בטוח` / `זקוק לעזרה` בטלגרם, ומיסוך מלא של `chat_id`/`user_id`.
- **`Geofencing` זמני**: עקיפת יישובים ממוקדת ומוגבלת בזמן (`TTL`, ברירת מחדל `4h`, עד `24h`) לפי עיר או קואורדינטות חד-פעמיות בתחומי ישראל ללא שמירת היסטוריית GPS.
- **חלון צף (`TopMost Overlay`) ושחזור ב-`all_clear`**: שדרוג `services/local_pc_bridge/shelter_router.py` לתמיכה אופציונלית בחלון ספירה לאחור צף ב-Windows (`PC_SHELTER_LIVE_OS=true`) והוספת `POST /pc/shelter/restore` לביטול השתקה והחזרת `focus_guard`.
- **הכרזה קולית ומענה ללא ידיים (`voice-pwa`)**: הוספת `GET /api/v1/oref/voice-status` ומודול `web/voice-pwa/oref_voice.js` להקראת מצב האיום וזמן המיגון ושאילתות קוליות מהירות.
- **סצנות מותאמות-קטגוריה ל-`Home Assistant`**: הרחבה תואמת-לאחור של `oref_ha_webhook.py` עם `scene_hint`, `recommended_actions` ו-`previous_scene_restore` תחת אותה הגנת `SSRF` ו-`HTTPS allowlist`.
- **הגנה על פגישות פעילות (`HITL`)**: מודול `oref_meeting_guard.py` המייצר הצעת `HITL v2` (`oref_notify_meeting_pause`, `MEDIUM`, `allow_auto_approve: false`) כאשר אזעקה קריטית חופפת לפגישה פעילה.
- **ניטור מסדרון נסיעה ונתב"ג**: הרחבת `oref_briefing_provider.py` והוספת `GET /api/v1/oref/corridor` + `/oref corridor` לבדיקת אזעקות בנתיב נסיעה ובאזור `לוד` / `איירפורט סיטי` / `נתב"ג`.
- **מפת ישראל אינטראקטיבית ו-`Heatmap` בדשבורד**: הוספת `web/control-plane/oref_map_panel.js` (ללא CDN חיצוני, `SVG` בטוח מ-`XSS`) עם פילטרים לפי קטגוריה, פרופיל וטווח `7`/`30` ימים, וסיכום `quietest_hours`.
- **כרטיסי הנחיות התגוננות `Offline`**: הוספת `shared/oref_playbooks_data.py`, נקודת קצה `GET /api/v1/oref/playbooks` ופקודת `/oref playbook <category>` עם צעדים קצרים לכל קטגוריית איום וקישור ל-`https://www.oref.org.il`.
- **מצב `Replay` וסימולציית תרחישים**: הוספת `POST /api/v1/oref/replay` (מוגבל קצב, מסומן `is_drill: true`, מוחרג מסטטיסטיקות אמת) להזרמת תרחישים ל-`SSE` של הדשבורד לבדיקת `UI` ו-`debounce`.
- **הרחבת כלי `MCP` `#90` (`oref_alerts_ops`)**: הוספת פעולות קריאה בלבד (`playbooks`, `corridor`, `checkin_status`) תוך שמירה מלאה על התאימות לאחור.

## Capabilities

### New Capabilities
- `oref-alerts-v3`: מרחיב את מערך ההתרעות המבצעי של פיקוד העורף בשכבת תגובה ואינטראקציה — ניווט למקלטים, צ'ק-אין משפחתי, `Geofencing` זמני, חלון `TopMost` ושחזור `all_clear` ב-Windows, ממשק קולי ב-`voice-pwa`, סצנות `Home Assistant`, הגנת פגישות דרך `HITL`, ניטור נסיעה ונתב"ג, מפת `SVG` ו-`Heatmap` ב-`Control Plane`, הנחיות התגוננות `Offline` ומצב `Replay` דטרמיניסטי.

### Modified Capabilities
<!-- אין שינוי שובר או שינוי דרישה ב-specs קיימים; כל יכולות Phase 44/45 נשארות תואמות לאחור במלואן. -->

## Non-Goals / Out of Scope

- **אין שינוי במונולית המורשה `app/`**: כל קוד חדש יתווסף אך ורק תחת `services/`, `shared/`, `web/`, `evals/` ו-`tests/`.
- **אין החלפה למערכת ההתרעה הרשמית**: המערכת אינה תחליף לצופר, לרדיו או לאפליקציה הרשמית של פיקוד העורף, וכל פלט ימשיך לשאת `safety_disclaimer`.
- **אין שליחת הודעות אוטומטית למשתתפי פגישה ללא אישור**: התראת פגישה מנותבת כברירת מחדל דרך `HITL v2` (`allow_auto_approve: false`) אלא אם הופעל `opt-in` מפורש.
- **אין שמירת היסטוריית GPS רציפה**: ה-`Geofencing` הזמני מעבד קואורדינטה חד-פעמית בלבד למיפוי אזור ומוגבל ב-`TTL`.
- **אין שימוש בספריות מפות חיצוניות / CDN**: המפה האינטראקטיבית ב-`web/control-plane/` תיבנה כ-`SVG` מקומי מלא ללא תלות רשת חיצונית.
- **אין דחיסה של קבצים חדשים מעל 200 שורות**: כל מודול Python חדש יעמוד בתקרה של `scripts/check_line_limits.py`.

## Impact

- **שירותים מושפעים**: `services/oref_alerts_service/`, `services/notification_service/`, `services/local_pc_bridge/`, `services/api_gateway/`, `services/hitl_service/`, `services/mcp_server_service/`, `shared/`.
- **ממשקי משתמש**: `web/control-plane/` (`oref_map_panel.js`, `index.html`, `oref_panel.js`, `styles.css`), `web/voice-pwa/` (`oref_voice.js`, `index.html`, `app.js`).
- **בדיקות ו-Evals**: קובצי בדיקה ייעודיים תחת `tests/` (`test_oref_v3_*.py`) והערכות דטרמיניסטיות תחת `evals/oref_alerts_v3.py`.
- **תלויות חיצוניות**: אין חבילות חובה חדשות ל-`requirements.txt` (כל היכולות משתמשות ב-stdlib, `httpx`, `pydantic`, `FastAPI` ובספריות שכבר קיימות בפרויקט; חלון `TopMost` ב-Windows משתמש ב-`tkinter` המובנה בלבד כאשר `PC_SHELTER_LIVE_OS=true`).

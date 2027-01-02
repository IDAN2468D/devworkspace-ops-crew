# Design

## Context

`oref-alerts-v3` (Phase 47) בנוי מעל תשתית `Phase 44` (`oref-alerts-mcp`) ו-`Phase 45` (`oref-alerts-v2`) ללא שינוי שובר. המוטיבציה וההיקף המלא מופיעים ב-`proposal.md`, והחוזים המדויקים ב-`specs/oref-alerts-v3/spec.md`.

אילוצים מרכזיים מהמאגר:
- תקרת **200 שורות** לכל קובץ Python תחת `services/`, `shared/` ו-`evals/` (`scripts/check_line_limits.py`).
- קובצי הליבה הקיימים כבר קרובים לתקרה: `services/oref_alerts_service/main.py` (`197` שורות), `services/notification_service/services/oref_event_handler.py` (`195`), `services/notification_service/services/oref_commands.py` (`188`), `services/notification_service/services/oref_ha_webhook.py` (`180`), `services/notification_service/routers/telegram_callbacks.py` (`170`).
- איסור מוחלט על עריכת `app/` המורשתי ועל תלויות `CDN` חיצוניות ב-`web/`.

## Goals / Non-Goals

**Goals:**
- פיצול נקי למודולים ייעודיים תחת `services/` ו-`shared/` כך שכל מודול חדש או ערוך יישאר `<= 200` שורות.
- מימוש דטרמיניסטי ובטוח ב-`CI` (ללא רשת חיצונית, ללא `ctypes`/`tkinter` ב-`pytest`) עם `offline_fallback` מלא.
- שמירה על `RBAC`, `SSRF allowlist`, מיסוך `PII`, עטיפת `untrusted_data` ו-`safety_disclaimer` בכל זרימה.
- שילוב הדוק עם השירותים הקיימים (`israel_lifeops_service`, `local_pc_bridge`, `api_gateway`, `hitl_service`, `web/control-plane`, `web/voice-pwa`).

**Non-Goals:**
- אין שינוי ב-`app/`, בסכמות `Phase 44`/`45` הקיימות, או ב-`requirements.txt`.
- אין שמירת GPS מתמשך (רק אזור מנורמל + `TTL`).
- אין שליחה אוטומטית למשתתפי פגישה ללא `HITL` (למעט `opt-in` מפורש).

## Decisions

### 1. פיצול ל-`APIRouter` ומודולי `v3` ייעודיים (במקום הרחבת קבצים קרובים ל-200 שורות)
- **בחירה**: יצירת `v3_router.py` ב-`oref_alerts_service` וחיבורו ב-`app.include_router(...)` מתוך `main.py` (שורה אחת ב-`main.py`).
- **חלופה שנשקלה**: הוספת כל ה-endpoints ישירות ל-`main.py` — נפסלה כי `main.py` עומד על `197` שורות.

### 2. אחסון קליל מוגבל-זיכרון + TTL ל-Check-ins ו-Geofencing
- **בחירה**: `OrefV3StateStore` ייעודי (`services/oref_alerts_service/v3_store.py`) עם `threading.Lock`, תמיכה ב-`tenant_id`, הגבלת כמות רשומות (`LRU`/`TTL`) ומיסוך `chat_id`/`user_id` מיידי ב-response ובלוגים.
- **חלופה שנשקלה**: הוספת טבלאות SQL חדשות חובה — נדחתה ל-v3 כדי לא לשנות את סכמת ה-migrations הקיימת; ניתן להרחיב ל-PostgreSQL בהמשך ללא שינוי חוזה API.

### 3. `TopMost` Overlay מובנה ב-Windows עם `graceful fallback`
- **בחירה**: מימוש `shelter_overlay.py` ב-`services/local_pc_bridge/` המשתמש ב-`tkinter` סטנדרטי ב-thread ייעודי אך ורק כש-`sys.platform == "win32"` ו-`PC_SHELTER_LIVE_OS=true` וללא `PYTEST_CURRENT_TEST`. בכל סביבה אחרת מוחזר מצב `mock`/`dry_run` נקי.
- **חלופה שנשקלה**: התקנת תלות חיצונית (`plyer`/`win10toast`) — נפסלה למניעת ניפוח `requirements.txt`.

### 4. מפת `SVG` אינטראקטיבית מקומית ב-`web/control-plane/oref_map_panel.js`
- **בחירה**: רינדור `SVG` מתוך קואורדינטות אזורי ישראל שכבר קיימות (`shared/oref_zones_data.py` נחשף דרך `/api/v1/oref/stats` + `heatmap_zones` אופציונלי), עם `createElementNS` ו-`textContent` בלבד (ללא `innerHTML`).
- **חלופה שנשקלה**: שימוש ב-`Leaflet`/`Mapbox` מ-CDN — נפסלה עקב אילוץ Offline ואבטחת CSP.

### 5. הרחבת `oref_ha_webhook.py` באמצעות טבלת סצנות סטטית ב-`shared/schemas_phase47_oref.py`
- **בחירה**: שמירת מיפוי `THREAT_SCENE_MAP` ב-`shared/schemas_phase47_oref.py` וקריאה בשורה אחת מ-`build_ha_webhook_payload` תוך שמירה על `<= 200` שורות ב-`oref_ha_webhook.py`.

### 6. הגנת פגישות דרך `HITL v2`
- **בחירה**: יצירת `services/notification_service/services/oref_meeting_guard.py` + `services/hitl_service/handlers_phase47_oref.py` (`oref_notify_meeting_pause`, `risk_level: "MEDIUM"`, `allow_auto_approve: false`) כך שלא נשלחת הודעה חיצונית ללא אישור אנושי מפורש.

## File Map & 200-Line Ceiling Verification

### קבצים חדשים
| קובץ | תפקיד | תקרת שורות צפויה |
|---|---|---|
| `shared/schemas_phase47_oref.py` | סכמות Pydantic v2, קודי שגיאה (`OREF_CHECKIN_NOT_FOUND`, `OREF_REPLAY_RATE_LIMITED`, `OREF_MEETING_FORBIDDEN`), `THREAT_SCENE_MAP`, ומודלי `CheckIn`/`Geofence`/`Corridor`/`Replay`/`VoiceStatus` | `<= 190` |
| `shared/oref_playbooks_data.py` | כרטיסי הנחיות התגוננות `Offline` לכל `ThreatCategory` + קישור `https://www.oref.org.il` | `<= 140` |
| `services/oref_alerts_service/v3_store.py` | ניהול סשני `checkins`, `geofence` עם `TTL` ו-rate limit ל-`replay` (מבודד `tenant_id`) | `<= 180` |
| `services/oref_alerts_service/v3_corridor.py` | ניתוח מסדרון נסיעה, אזור `נתב"ג`, `quietest_hours` ו-`voice-status` עברי | `<= 170` |
| `services/oref_alerts_service/v3_router.py` | FastAPI `APIRouter` לכל נתיבי `/api/v1/oref/{playbooks,checkins,geofence,corridor,voice-status,replay,meeting-pause-proposal}` | `<= 195` |
| `services/notification_service/services/oref_v3_commands.py` | פקודות `/oref shelter|checkin|geo|corridor|playbook` ו-callbacks `oref_shelter:` / `oref_chk:` + קישורי Google Maps/Waze | `<= 195` |
| `services/notification_service/services/oref_meeting_guard.py` | בניית הצעת `HITL v2` להשהיית פגישה חופפת להתראה קריטית | `<= 110` |
| `services/local_pc_bridge/shelter_overlay.py` | חלון `TopMost` אופציונלי ב-Windows (`tkinter` מובנה) + `unmute` ושחזור `focus_guard` | `<= 160` |
| `services/hitl_service/handlers_phase47_oref.py` | handler מבוקר ל-`oref_notify_meeting_pause` (`MEDIUM`, `allow_auto_approve: false`) | `<= 120` |
| `services/mcp_server_service/tools_oref_v3.py` | פעולות קריאה בלבד ב-MCP `#90` (`playbooks`, `corridor`, `checkin_status`) | `<= 120` |
| `evals/oref_alerts_v3.py` | בדיקות איכות דטרמיניסטיות ל-`oref-alerts-v3` | `<= 150` |
| `web/control-plane/oref_map_panel.js` | מפת ישראל `SVG` מקומית, `Heatmap`, פילטרים ותצוגת `quietest_hours` | JS (Offline, ללא CDN) |
| `web/voice-pwa/oref_voice.js` | הקראת `speech_text` ושאילתות קוליות מהירות מול `/api/v1/oref/voice-status` | JS (Offline, ללא CDN) |
| `tests/test_oref_v3_api.py` | בדיקות REST לכל נקודות הקצה של v3 + `stats.quietest_hours` | pytest |
| `tests/test_oref_v3_integrations.py` | בדיקות `shelter_overlay`, `oref_ha_webhook` scenes, `meeting_guard`, `HITL` ו-`MCP #90` | pytest |
| `tests/test_oref_v3_telegram.py` | בדיקות `/oref shelter|checkin|geo|corridor|playbook` ו-callbacks | pytest |

### קבצים קיימים עם עדכון מינימלי
| קובץ | שינוי | עמידה בתקרת 200 שורות |
|---|---|---|
| `services/oref_alerts_service/main.py` | הוספת `app.include_router(create_v3_router(app.state.poller))` בלבד | `<= 200` (`197 → 199`) |
| `services/oref_alerts_service/storage_ro.py` | הוספת `quietest_hours` אופציונלי בחישוב `stats` | `<= 200` (ייבדק ב-`check_line_limits.py`) |
| `services/notification_service/services/oref_commands.py` | ניתוב תתי-פקודות חדשות ל-`oref_v3_commands.py` וכפתור `מקלט קרוב` | `<= 200` |
| `services/notification_service/routers/telegram_callbacks.py` | הוספת קידומות `oref_shelter:` ו-`oref_chk:` ל-`oref_v3_commands.py` | `<= 200` |
| `services/notification_service/services/oref_ha_webhook.py` | העשרת payload ב-`scene_hint`, `recommended_actions`, `previous_scene_restore` | `<= 200` |
| `services/notification_service/services/oref_event_handler.py` | קריאה לא-חוסמת ל-`POST /pc/shelter/restore` ב-`all_clear` כשמופעל `opt-in` | `<= 200` |
| `services/local_pc_bridge/shelter_router.py` | חיווט `overlay_countdown` ו-`POST /pc/shelter/restore` דרך `shelter_overlay.py` | `<= 200` |
| `services/mcp_server_service/tools_oref_alerts.py` | הרחבת `OREF_V2_READ_ACTIONS` והאצלה ל-`tools_oref_v3.py` | `<= 200` |
| `services/hitl_service/handlers.py` | רישום `oref_notify_meeting_pause` | `<= 200` |
| `services/hitl_service/policies.yaml` | מדיניות `MEDIUM`, `allow_auto_approve: false` עבור `oref_notify_meeting_pause` | YAML |
| `services/api_gateway/command_center_oref.py` | העברת שדות `quietest_hours`/`heatmap` בטוחים ושידור אירועי `replay` (`is_drill: true`) | `<= 200` |
| `web/control-plane/index.html` + `styles.css` | הכללת `oref_map_panel.js` וקונטיינר `SVG` מקומי | UI |
| `web/voice-pwa/index.html` | הכללת `oref_voice.js` וכפתור/פאנל בדיקת סטטוס קולי | UI |

## Risks / Trade-offs

- **`[Risk] התנגשות תקרת 200 שורות בקבצים קיימים קרובים לגבול (188–197 שורות)`** → כל לוגיקת v3 נכתבת בקובצי `*_v3.py` נפרדים, ובקבצים הקיימים מתווספות 1–6 שורות האצלה בלבד; אם קובץ קיים יחרוג משורה 200, יפוצל מיידית לפני סיום.
- **`[Risk] הזרקת XSS דרך שמות יישובים/מקלטים בכרטיסי Telegram או במפת SVG`** → שימוש קפדני ב-`html.escape(..., quote=True)` ב-Telegram וב-`createElementNS` / `textContent` בלבד ב-JS.
- **`[Risk] הרעלת סטטיסטיקות אמת מאירועי Replay`** → כל אירוע `Replay` מסומן קשיח כ-`is_drill: true` ו-`source: "replay"`, ונחסם מ-`stats` כברירת מחדל (`include_drills=false`).
- **`[Risk] פגיעה בביצועי התראה עקב timeout מ-data.gov.il או PC Bridge`** → כל side-effect (`shelters`, `restore`, `webhook`, `meeting_guard`) מופעל כלא-חוסם (`non-blocking`) עם timeout קצר (`<= 4s`).
- **`[Risk] דליפת PII בצ'ק-אין או geofence`** → מיסוך `chat_id`/`user_id` (`****1234`) לפני רישום לוג או החזרה ב-API/SSE, והמרת `lat`/`lng` לשם יישוב בלבד ללא שמירת נקודות GPS.

## Migration Plan

1. כל תוספות `v3` הן `additive` בלבד — אין צורך ב-migration שובר.
2. פיצ'רים בעלי השפעה צדדית (חלון `TopMost`, `Home Assistant scenes`, הודעות פגישה) נשמרים כבויים כברירת מחדל (`opt-in`).
3. **Rollback**: הסרת חיבור ה-`v3_router` או החזרת commit מחזירה את המערכת להתנהגות `Phase 45` המלאה ללא אובדן נתונים.

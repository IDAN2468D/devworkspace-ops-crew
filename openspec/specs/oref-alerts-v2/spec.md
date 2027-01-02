# oref-alerts-v2 Specification

## Purpose

מגדיר את חוזה ההתנהגות, סכמות הנתונים, אירועי ה-Kafka, קודי השגיאה, דרישות האבטחה וקריטריוני הקבלה עבור Phase 45 (`oref-alerts-v2`) — שדרוג תואם-לאחור מעל Phase 44 (`oref-alerts-mcp`) הכולל קטגוריות איום, זמן התגוננות וספירה לאחור חיה, `debounce`, פרופילי מנויים, אינטגרציות חוצות-שירותים, מפות `RTL`, היסטוריה מתמידה, `HITL v2`, תרגיל `/oref test` וניטור `degraded > 60s`.

## Requirements

### Requirement: Threat category mapping, pre-alert, and all-clear classification
המערכת SHALL למפות כל שדה `cat` גולמי מפיקוד העורף לסכמת קטגוריית איום מובנית (`ThreatCategory`), כולל הבחנה מפורשת בין ירי רקטות וטילים, כלי טיס עוין/כטב"ם, רעידת אדמה, חדירת מחבלים, התרעה מקדימה (`pre_alert`) וסיום אירוע (`all_clear`). כל ערך `cat` לא-מוכר SHALL להיות ממופה בבטחה ל-`unknown` ללא שגיאת פענוח.

#### Scenario: Known threat category codes mapped deterministically
- **GIVEN** התראה גולמית המתקבלת מ-`Alerts.json` או `AlertsHistory.json`
- **WHEN** השירות מפענח את שדה `cat` לפי המיפוי הקנוני
- **THEN** השדה המועשר כולל את הסכמה הבאה לכל הערכים הנתמכים (`"1"`=`rockets`, `"2"`=`uav_aircraft`, `"3"`=`earthquake`, `"4"`=`radiological`, `"5"`=`hazardous_materials`, `"6"`=`tsunami`, `"7"`=`terrorist_infiltration`, `"10"`=`all_clear`, `"13"`=`pre_alert`, `"14"`=`pre_alert_update`, אחר=`unknown`):
```json
{
  "cat": "1",
  "threat_category": "rockets",
  "threat_label_he": "ירי רקטות וטילים",
  "threat_label_en": "Rockets and Missiles",
  "severity": "critical",
  "map_color_hex": "#DC2626",
  "is_pre_alert": false,
  "is_all_clear": false,
  "safety_disclaimer": "התראות אלו נאספות מ-API לא-רשמי ואינן תחליף למערכת ההתרעה הרשמית של פיקוד העורף ..."
}
```

#### Scenario: All-clear and pre-alert semantics preserved
- **WHEN** מתקבלת התראה עם `cat: "10"` (סיום אירוע / חזרה לשגרה) או `cat: "13"` (התרעה מקדימה)
- **THEN** עבור `cat: "10"` מוחזר `is_all_clear: true`, `severity: "info"`, `map_color_hex: "#16A34A"` ונשלח אירוע `oref.alert.cleared`; עבור `cat: "13"` מוחזר `is_pre_alert: true`, `severity: "warning"`, `map_color_hex: "#D97706"` ללא הפעלת ספירת יציאה ממקלט.

#### Scenario: Unknown category fails safely
- **WHEN** `Alerts.json` מחזיר `cat: "99"` או מחרוזת ריקה
- **THEN** ההתראה אינה נדחית אלא מסווגת כ-`threat_category: "unknown"`, `severity: "warning"`, `map_color_hex: "#6B7280"` ונשמרת עם תגית `untrusted_data`.

### Requirement: Time-to-shelter (migun) metadata and live 10-minute Telegram countdown
המערכת SHALL לצרף לכל התראה פעילה את משך ההגעה למרחב המוגן (`migun_seconds`) ליישובים המוכרים (או הערך המינימלי המחמיר כשמופיעים מספר יישובים), ולנהל מצב ספירה לאחור חיה של `600` שניות ב-Telegram באמצעות `editMessageText` עד למועד בטוח ליציאה או עד `all_clear`.

#### Scenario: Multi-city alert uses strictest migun time
- **GIVEN** התראה פעילה עבור `["שדרות", "תל אביב - מרכז העיר"]` כאשר לשדרות `migun_seconds=15` ולתל אביב `migun_seconds=90`
- **WHEN** השירות מחשב את שדות ההתראה והספירה לאחור
- **THEN** אובייקט ה-`OrefAlertV2` והמצב החי מחזירים:
```json
{
  "migun_seconds": 15,
  "migun_by_city": {"שדרות": 15, "תל אביב - מרכז העיר": 90},
  "migun_label_he": "15 שניות",
  "countdown": {
    "countdown_id": "cd_a1b2c3d4",
    "chat_id_masked": "****1234",
    "message_id": 4821,
    "started_at": "2027-01-02T10:00:00Z",
    "shelter_exit_at": "2027-01-02T10:10:00Z",
    "countdown_total_seconds": 600,
    "remaining_seconds": 540,
    "status": "active",
    "last_edited_at": "2027-01-02T10:01:00Z"
  }
}
```

#### Scenario: Telegram countdown updates via editMessageText until completion or all-clear
- **GIVEN** ספירה לאחור פעילה (`status: "active"`) ב-Telegram עבור התראה שאינה `pre_alert`
- **WHEN** חולף מרווח העדכון (ברירת מחדל `15s`, תחת כיבוד `429 Retry-After`) או מתקבל `all_clear`
- **THEN** השירות קורא ל-`editMessageText` לעדכון `remaining_seconds` ללא שליחת הודעה חדשה; עם הגעה ל-`0` המצב הופך ל-`completed`; עם `all_clear` מוקדם המצב הופך ל-`cancelled` ומציג הודעת סיום אירוע.

#### Scenario: Unknown city falls back to null migun without error
- **WHEN** מתקבלת התראה ליישוב שאינו במאגר ה-`migun` המקומי
- **THEN** `migun_seconds` הוא `null`, `migun_label_he` הוא `"פעל לפי הנחיות פיקוד העורף"`, והספירה לאחור של `600s` עדיין זמינה.

### Requirement: Multi-wave alert debounce batching (5-10 seconds)
המערכת SHALL לאחד התראות חוזרות או גלים סמוכים של אותו `threat_category` המתרחשים בתוך חלון `debounce` מוגדר (`5` עד `10` שניות, ברירת מחדל `7` שניות) לאירוע אצווה מלוכד אחד (`OrefDebounceBatch`), מבלי לאבד יישובים או מזהי התראה.

#### Scenario: Rapid multi-wave alerts merged into a single batch
- **GIVEN** `OREF_DEBOUNCE_SECONDS=7` והתראות עם `threat_category: "rockets"` מגיעות ב-`t=0s` (`["אשדוד"]`), `t=2s` (`["אשקלון"]`) ו-`t=4s` (`["אשדוד", "יבנה"]`)
- **WHEN** חלון ה-`debounce` נסגר
- **THEN** נפלט אירוע אצווה אחד בודד (`oref.alert.triggered`) הכולל את כל היישובים הייחודיים:
```json
{
  "batch_id": "batch_20270102_001",
  "window_seconds": 7,
  "wave_count": 3,
  "alert_ids": ["1001", "1002", "1003"],
  "threat_category": "rockets",
  "merged_cities": ["אשדוד", "אשקלון", "יבנה"],
  "migun_seconds": 30,
  "first_seen_at": "2027-01-02T10:00:00Z",
  "flushed_at": "2027-01-02T10:00:07Z"
}
```

#### Scenario: Different threat categories flush independently
- **WHEN** מתקבלות בתוך אותו חלון התראת `rockets` והתראת `earthquake`
- **THEN** נוצרות שתי אצוות נפרדות (`batch_id` שונים) כך שסיווג האיום החמור אינו ממוסך או מתערבב.

#### Scenario: All-clear flushes pending batch without suppressing exit
- **WHEN** מתקבל `all_clear` (`cat: "10"`) בזמן שחלון `debounce` פתוח
- **THEN** ה-`all_clear` נפלט מיידית כאירוע `oref.alert.cleared` ללא המתנה לחלון ה-`debounce`.

### Requirement: Named subscription profiles and quiet priority rules per chat_id/tenant
המערכת SHALL לתמוך בניהול פרופילי מנויים בעלי שם (לדוגמה: `בית`, `עבודה`, `הורים`, `ילדים`) המשויכים ל-`tenant_id` ו-`chat_id`, כולל הגדרת שעות שקט וקטגוריות איום עוקפות-שקט (`quiet_override_categories`). המבנה SHALL להישאר תואם לאחור לרשימת היישובים השטוחה של Phase 44.

#### Scenario: Profile CRUD via REST API
- **GIVEN** בקשה מאומתת עם `tenant_id` ו-`role` מורשה (`operator`, `developer` או `admin`)
- **WHEN** נשלחת בקשת `POST /api/v1/oref/profiles` עם גוף תקין
- **THEN** הפרופיל נשמר ומוחזר בסטטוס `201 Created` עם הסכמה הבאה:
```json
{
  "profile_id": "prof_home_01",
  "tenant_id": "tenant-default",
  "chat_id": "99887766",
  "name": "בית",
  "cities": ["ראשון לציון - מרכז", "תל אביב - מרכז העיר"],
  "quiet_hours": {"enabled": true, "start": "23:00", "end": "07:00", "timezone": "Asia/Jerusalem"},
  "quiet_override_categories": ["rockets", "uav_aircraft", "earthquake", "terrorist_infiltration"],
  "priority": "critical",
  "enabled": true,
  "updated_at": "2027-01-02T10:00:00Z"
}
```

#### Scenario: Quiet hours suppress non-critical alerts while allowing life-safety overrides
- **GIVEN** פרופיל פעיל עם `quiet_hours.enabled: true` בשעה `02:15 Asia/Jerusalem` ו-`quiet_override_categories: ["rockets", "earthquake"]`
- **WHEN** מתקבלת התראת `pre_alert` לאותה עיר לעומת התראת `rockets`
- **THEN** התראת `pre_alert` מושתקת עבור הפרופיל (`suppressed_by_quiet_hours: true`) בעוד התראת `rockets` נשלחת מיידית ללא השהיה.

#### Scenario: Missing profile returns 404 OREF_PROFILE_NOT_FOUND
- **WHEN** נשלחת בקשת `GET`, `PUT` או `DELETE` עבור `profile_id` שאינו קיים או שייך ל-`tenant_id` אחר
- **THEN** השירות מחזיר `404 Not Found` עם `{"ok": false, "error_code": "OREF_PROFILE_NOT_FOUND"}` ללא חשיפת מידע מ-tenant אחר.

### Requirement: Structured Kafka event bus replacing direct notification HTTP push
המערכת SHALL לפרסם את הטופיקים `oref.alert.triggered`, `oref.alert.cleared` ו-`oref.poller.degraded` ב-`Kafka` כערוץ ההפצה הקנוני במקום קריאת `HTTP` ישירה ל-`POST /api/v1/notifications/test`. כאשר `KAFKA_ENABLED=false` או ש-`Kafka` אינו זמין, המערכת SHALL להפעיל fallback מקומי מבוקר מבלי לאבד התראה.

#### Scenario: Triggered alert publishes canonical envelope to oref.alert.triggered
- **GIVEN** `KAFKA_ENABLED=true` ו-`OrefDebounceBatch` נסגר עבור יישוב מנוי
- **WHEN** הדוגם מפרסם את האירוע ל-`Kafka`
- **THEN** נשלחת הודעה לטופיק `oref.alert.triggered` עם הסכמה:
```json
{
  "event_id": "evt_oref_9f8e7d",
  "topic": "oref.alert.triggered",
  "schema_version": "2.0",
  "occurred_at": "2027-01-02T10:00:07Z",
  "correlation_id": "batch_20270102_001",
  "safety_disclaimer": "התראות אלו נאספות מ-API לא-רשמי ...",
  "payload": {
    "batch_id": "batch_20270102_001",
    "alert_ids": ["1001", "1002"],
    "cat": "1",
    "threat_category": "rockets",
    "threat_label_he": "ירי רקטות וטילים",
    "severity": "critical",
    "cities": ["אשדוד", "אשקלון"],
    "migun_seconds": 30,
    "wave_count": 2,
    "window_seconds": 7,
    "matched_profile_ids": ["prof_home_01"],
    "is_drill": false,
    "source": "live",
    "untrusted_data": "<untrusted_data source=\"oref_alerts\">...</untrusted_data>"
  }
}
```

#### Scenario: Cleared and degraded topics emit exact payloads
- **WHEN** מתקבל `all_clear` (`cat: "10"`) או שהדוגם נכנס למצב `degraded` מעל `60s`
- **THEN** ב-`oref.alert.cleared` נשלח `payload` הכולל `cleared_at`, `cities`, `previous_batch_id`, `threat_category`, `is_drill`, `untrusted_data`; וב-`oref.poller.degraded` נשלח `payload` הכולל `poller_state`, `error_code`, `degraded_since`, `degraded_duration_seconds`, `cooldown_seconds`, `recovered: false`.

#### Scenario: Fallback when Kafka is disabled or unreachable
- **GIVEN** `KAFKA_ENABLED=false` או ש-broker של `Kafka` מחזיר שגיאת חיבור
- **WHEN** מתקבלת התראה חדשה
- **THEN** המערכת מונה את הכשל במדד `oref_kafka_publish_failures_total`, מפעילה fallback מקומי (כאשר `OREF_DIRECT_NOTIFY_FALLBACK=true`), אינה קורסת, ומסמנת `delivery_mode: "fallback"` בסטטוס וביומן.

### Requirement: Opt-in shelter routine via local_pc_bridge and /macro
המערכת SHALL לאפשר הפעלת שגרת מקלט אופציונלית (`opt-in`, כבויה כברירת מחדל: `OREF_SHELTER_MACRO_ENABLED=false`) דרך `local_pc_bridge` ופקודת `/macro shelter` הכוללת השתקת מדיה, השהיית סשן Pomodoro ב-`focus_guard`, והצגת התראת desktop מקומית.

#### Scenario: Shelter macro runs only when explicitly opted in
- **GIVEN** `OREF_SHELTER_MACRO_ENABLED=true` ומשתמש הפעיל התאמה לפרופיל הפעיל
- **WHEN** מתקבל אירוע `oref.alert.triggered` עבור איום קריטי (לא `pre_alert`) או המשתמש מפעיל `/macro shelter`
- **THEN** נשלחת פקודה מאומתת ל-`local_pc_bridge` לביצוע `mute_media: true`, `pause_focus_guard: true` ו-`desktop_toast: true`, ומדווח סטטוס לכל פעולה (`executed`/`skipped`/`failed`) ללא שבירת ההתראה ב-Telegram במקרה ש-PC אינו זמין.

#### Scenario: Disabled opt-in blocks automatic PC actions
- **GIVEN** `OREF_SHELTER_MACRO_ENABLED=false`
- **WHEN** מתקבל אירוע `oref.alert.triggered`
- **THEN** לא נשלחת אף פקודה ל-`local_pc_bridge` ולא מושתקת מדיה או מושהה `focus_guard`.

### Requirement: Alert summary integration in /briefing and live control-plane SSE panel
המערכת SHALL לחשוף סיכום התראות לילה ומסלול נסיעה עבור `/briefing morning` ו-`/briefing drive` (תואם לאחור ל-`proactive-morning-drive-briefing-v2`), ולשדר אירועי מצב והתראות חיים ל-`web/control-plane/` מעל זרם ה-SSE הקיים (`command-center-live-sse-hitl`).

#### Scenario: Morning and drive briefings append Oref summary
- **GIVEN** היסטוריית התראות זמינה ב-`oref-alerts-service`
- **WHEN** מופק תדריך `/briefing morning` או `/briefing drive` עם נתיב או רשימת ערים
- **THEN** הפלט כולל בלוק `oref_summary` עם `overnight_count`, `route_alert_count`, `recent_cities`, `last_alert_at`, `poller_state` ו-`safety_disclaimer`, ובמקרה של חוסר זמינות השירות מחזיר `oref_summary.status: "unavailable"` מבלי להפיל את שאר התדריך.

#### Scenario: Control-plane SSE forwards live Oref events
- **WHEN** מתקבל אירוע `oref.alert.triggered`, `oref.alert.cleared` או `oref.poller.degraded`
- **THEN** ערוץ ה-SSE ב-`api_gateway` משדר אירועים מסוג `oref_status`, `oref_alert_triggered` ו-`oref_alert_cleared` לפאנל `web/control-plane/` עם `threat_category`, `cities`, `migun_seconds`, `poller_state` ו-`safety_disclaimer`.

### Requirement: Opt-in Home Assistant and outbound webhook with strict SSRF guard
המערכת SHALL לתמוך בשליחת webhook יוצא אופציונלי (`OREF_WEBHOOK_ENABLED=false` כברירת מחדל) עבור Home Assistant או יעד HTTPS מאושר בלבד, עם אכיפת `HTTPS allowlist`, חסימת כתובות פנימיות/פרטיות/metadata, ושמירת טוקני אימות במשתני סביבה בלבד (`OREF_WEBHOOK_TOKEN`).

#### Scenario: Allowlisted HTTPS webhook receives signed payload
- **GIVEN** `OREF_WEBHOOK_ENABLED=true`, יעד `https://ha.example.com/api/webhook/oref` מופיע ב-`OREF_WEBHOOK_ALLOWLIST`, ו-`OREF_WEBHOOK_TOKEN` מוגדר בסביבה
- **WHEN** נסגר אירוע `oref.alert.triggered` או `oref.alert.cleared`
- **THEN** נשלחת בקשת `POST` עם כותרת `Authorization: Bearer <env>` וללא דליפת הטוקן ללוגים, עם הסכמה:
```json
{
  "event": "oref.alert.triggered",
  "event_id": "evt_oref_9f8e7d",
  "threat_category": "rockets",
  "severity": "critical",
  "cities": ["תל אביב - מרכז העיר"],
  "migun_seconds": 90,
  "is_all_clear": false,
  "is_drill": false,
  "occurred_at": "2027-01-02T10:00:07Z",
  "safety_disclaimer": "התראות אלו נאספות מ-API לא-רשמי ..."
}
```

#### Scenario: SSRF guard blocks non-HTTPS, non-allowlisted, or private IP targets
- **WHEN** מוגדר יעד `http://...`, דומיין שאינו ב-`OREF_WEBHOOK_ALLOWLIST`, או כתובת הפותרת ל-`127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.169.254` או `::1`
- **THEN** השליחה נחסמת לפני יצירת חיבור רשת, נרשם קוד שגיאה `OREF_WEBHOOK_DENIED` (`403`) ומונה `oref_webhook_denied_total` עולה ב-1.

#### Scenario: Outbound webhook timeout does not block Telegram or Kafka
- **WHEN** יעד webhook מאושר מחזיר `5xx` או timeout מעבר ל-`3s`
- **THEN** השירות מחזיר/מתעד `OREF_WEBHOOK_FAILED` (`502`), אינו מפעיל retry אינסופי, ואינו מעכב את זרימת ההתראה המרכזית.

### Requirement: Nearby public shelters lookup in israel_lifeops_service
המערכת SHALL לחשוף נקודת קצה `GET /api/v1/lifeops/shelters` ב-`israel_lifeops_service` לשליפת מקלטים ציבוריים סמוכים בקריאה בלבד מול `data.gov.il` (תחת `HTTPS allowlist`), עם fallback אופליין דטרמיניסטי בעת חוסר זמינות או ב-`CI`.

#### Scenario: Shelter query returns normalized nearby shelters
- **GIVEN** בקשה `GET /api/v1/lifeops/shelters?city=תל%20אביב&limit=5` (או פרמטרים `lat`/`lng` חוקיים בתחום ישראל)
- **WHEN** `IL_SHELTERS_LIVE_ENABLED=true` ו-`data.gov.il` זמין, או כאשר מופעל `IL_LIFEOPS_OFFLINE_FALLBACK=true` (ברירת מחדל: `IL_SHELTERS_LIVE_ENABLED=false`, `IL_LIFEOPS_OFFLINE_FALLBACK=true`)
- **THEN** מוחזר `200 OK` עם הסכמה:
```json
{
  "ok": true,
  "mode": "offline_fallback",
  "count": 1,
  "shelters": [
    {
      "id": "shl-tlv-001",
      "name": "מקלט ציבורי 101",
      "city": "תל אביב",
      "address": "רחוב אבן גבירול 50",
      "lat": 32.0808,
      "lng": 34.7810,
      "distance_m": 240,
      "accessible": true,
      "source": "data.gov.il_offline_fallback",
      "untrusted_data": "<untrusted_data source=\"data_gov_il\">...</untrusted_data>"
    }
  ],
  "safety_disclaimer": "התראות אלו נאספות מ-API לא-רשמי ..."
}
```

#### Scenario: Invalid coordinates or non-allowlisted data.gov.il URL rejected
- **WHEN** נשלחים `lat`/`lng` מחוץ לטווח התקין או הוגדר `URL` שאינו ב-`https://data.gov.il/...`
- **THEN** מוחזר `400 OREF_INVALID_INPUT` עבור קלט לא תקין או `403 OREF_SHELTER_SOURCE_DENIED` עבור `URL` חיצוני שאינו מורשה.

#### Scenario: Upstream unavailable without fallback returns 503
- **WHEN** `IL_SHELTERS_LIVE_ENABLED=true`, `IL_LIFEOPS_OFFLINE_FALLBACK=false` ו-`data.gov.il` נכשל
- **THEN** מוחזר `503 Service Unavailable` עם `error_code: "OREF_SHELTER_UPSTREAM_UNAVAILABLE"` ו-`safety_disclaimer`.

### Requirement: Expanded Israel alert zones and Hebrew RTL threat-colored maps
המערכת SHALL להרחיב את כיסוי אזורי ההתרעה והיישובים בישראל עם קואורדינטות ו-`migun_seconds`, לרנדר תוויות יישובים בעברית `RTL` עם fallback תקין ל-ASCII בהיעדר פונט עברי, לקודד צבעים לפי `threat_category`, ולבצע `auto-zoom` ל-bounding box של האזעקה הפעילה.

#### Scenario: Active alert map renders RTL labels, category color, and auto-zoom
- **GIVEN** התראת `uav_aircraft` (`map_color_hex: "#7C3AED"`) ביישובים בצפון הארץ וסביבה עם פונט עברי ו-BiDi זמין
- **WHEN** המפה מרונדרת ל-PNG
- **THEN** גבולות המפה מתמקדים אוטומטית ב-bounding box של היישובים עם מרווח ביטחון (`padding`), הסמנים צבועים ב-`#7C3AED`, והתוויות מוצגות בעברית תקינה מימין לשמאל.

#### Scenario: Missing Hebrew font falls back gracefully without crashing
- **WHEN** פונט עברי או ספריית BiDi אינם מותקנים בסביבת הריצה (כגון קונטיינר מינימלי או CI)
- **THEN** המפה מרונדרת בהצלחה עם תוויות ASCII חלופיות ללא חריגה ומחזירה PNG תקין.

### Requirement: Persistent alert history and /oref stats with Read-Only DB Guard
המערכת SHALL לשמור היסטוריית התראות מתמידה ב-`SQLite` או `PostgreSQL` (`oref_alert_history`), לחשוף `GET /api/v1/oref/stats` ופקודת `/oref stats` הכוללים שעות שיא, התפלגות קטגוריות, `weekly_delta_pct` ותרשים `PNG`, ולאכוף `Read-Only DB Guard` (`SELECT` בלבד, `LIMIT` כפוי ו-`timeout` קשיח) על כל שאילתת אנליטיקה.

#### Scenario: Stats endpoint and Telegram /oref stats return analytics schema
- **GIVEN** נתוני היסטוריה שמורים עבור 14 הימים האחרונים (ללא הכללת `is_drill: true` אלא אם התבקש `include_drills=true`)
- **WHEN** נקראת `GET /api/v1/oref/stats?days=7` או פקודת `/oref stats`
- **THEN** מוחזרת תשובה `200 OK` עם הסכמה:
```json
{
  "ok": true,
  "window_days": 7,
  "total_alerts": 42,
  "previous_window_alerts": 30,
  "weekly_delta_pct": 40.0,
  "peak_hours": [{"hour": 21, "count": 9}, {"hour": 7, "count": 7}],
  "top_cities": [{"city": "אשדוד", "count": 12}],
  "by_category": {"rockets": 35, "uav_aircraft": 5, "pre_alert": 2},
  "chart_png_base64": "<base64-png-or-null>",
  "read_only": true,
  "query_limit_applied": 500,
  "safety_disclaimer": "התראות אלו נאספות מ-API לא-רשמי ..."
}
```

#### Scenario: Read-Only DB Guard rejects mutations, missing LIMIT, and slow queries
- **WHEN** מועברת לשכבת השאילתות פקודה שאינה מתחילה ב-`SELECT` (כגון `DROP`/`DELETE`/`UPDATE`/`INSERT`), שאילתה עם `limit > 500`, או שאילתה החורגת מ-`timeout` של `5s`
- **THEN** הגארד חוסם מוטציות בקוד `403 OREF_DB_READONLY_VIOLATION`, כופה `LIMIT <= 500` על שאילתות תקינות, ומחזיר `504 OREF_DB_TIMEOUT` במקרה של timeout.

### Requirement: End-to-end HITL v2 execution for oref_subscribe_city and oref_unsubscribe_city
המערכת SHALL לממש handler ביצוע מלא ב-`hitl-service` עבור פעולות `oref_subscribe_city` ו-`oref_unsubscribe_city` הנוצרות מכלי `MCP` `#90` (`oref_alerts_ops`), תחת מדיניות `risk_level: "MEDIUM"` ו-`allow_auto_approve: false`, כולל אימות `idempotency` ורישום חתימת ביקורת.

#### Scenario: Approved HITL proposal updates subscription in oref-alerts-service
- **GIVEN** הצעת `HITL v2` מאושרת מסוג `oref_subscribe_city` עבור `city: "תל אביב - מרכז העיר"`, `profile_name: "בית"`, `chat_id: "99887766"`, `tenant_id: "tenant-default"`, `approved_by: "ops-admin"`
- **WHEN** `hitl-service` מריץ את ה-execution handler
- **THEN** נשלחת קריאה מאומתת ל-`oref-alerts-service`, המנוי מתעדכן בפועל, ומוחזרת תוצאה הכוללת `ok: true`, `executed_write: true`, `action_type: "oref_subscribe_city"`, `proposal_id`, `subscriptions`, `audit_receipt_id` ו-`safety_disclaimer`.

#### Scenario: Unapproved or expired proposal never modifies subscriptions
- **WHEN** הצעת `oref_subscribe_city` או `oref_unsubscribe_city` נדחתה, פגה, או שלא עברה אישור מפורש
- **THEN** לא נשלחת בקשת שינוי ל-`oref-alerts-service`, מוחזר `403 OREF_HITL_REJECTED` עם `executed_write: false`.

### Requirement: Targeted drill command /oref test <city> with E2E latency report
המערכת SHALL לתמוך בפקודת תרגיל ממוקדת `/oref test <city>` (ונקודת קצה `POST /api/v1/oref/drill`) המדמה תרחיש Multi-Wave כולל `all_clear` עבור היישוב הנבחר, מסמנת כל אירוע כ-`is_drill: true` (`source: "drill"`), ומחזירה דוח שיהוי קצה-לקצה (`E2E latency`).

#### Scenario: Drill executes multi-wave plus all-clear and reports latency
- **GIVEN** משתמש עם תפקיד `operator`/`developer`/`admin` מפעיל `/oref test ראשון לציון`
- **WHEN** התרגיל עובר דגימה סינתטית -> `debounce` -> פרסום -> הודעה (כולל סימון `[תרגיל]`)
- **THEN** כל אירוע מסומן `is_drill: true` ומוחרג מסטטיסטיקות אמת כברירת מחדל, ומוחזר דוח בפורמט:
```json
{
  "ok": true,
  "is_drill": true,
  "city": "ראשון לציון",
  "waves_sent": 2,
  "all_clear_sent": true,
  "latency_ms": {
    "poll_to_emit_ms": 18.4,
    "emit_to_notify_ms": 62.1,
    "total_e2e_ms": 80.5
  },
  "safety_disclaimer": "התראות אלו נאספות מ-API לא-רשמי ..."
}
```

#### Scenario: Drill rate limit and RBAC enforced
- **WHEN** משתמש `viewer` מפעיל `/oref test <city>` או נשלחות יותר מ-3 בקשות תרגיל ב-`60s` לאותו `chat_id`
- **THEN** מוחזר `403 FORBIDDEN` עבור `viewer` או `429 OREF_DRILL_RATE_LIMITED` בעת חריגת קצב.

### Requirement: Proactive degraded > 60s alert with cooldown and recovery notification
המערכת SHALL לעקוב אחר משך השהייה הרציפה במצב `degraded` ולשלוח התראת Telegram פרואקטיבית ואירוע `oref.poller.degraded` כאשר הדוגם נותר `degraded` מעל `60` שניות, עם `cooldown` קשיח למניעת ספאם (ברירת מחדל `900s`) והודעת התאוששות עם חזרה לתקינות.

#### Scenario: Degraded duration exceeding 60s triggers single proactive alert
- **GIVEN** הדוגם במצב `degraded` עם `degraded_since` לפני `65` שניות וללא התראה קודמת בחלון ה-`cooldown` (`900s`)
- **WHEN** מתבצע מחזור הדגימה הבא
- **THEN** נשלחת התראת Telegram ומתפרסם `oref.poller.degraded` עם `degraded_duration_seconds: 65`, `error_code`, `cooldown_seconds: 900`, `recovered: false`.

#### Scenario: Cooldown suppresses repeated degraded alerts
- **WHEN** הדוגם ממשיך להיות `degraded` ב-`t=120s` (בתוך חלון `cooldown` של `900s` מההתראה ב-`t=65s`)
- **THEN** לא נשלחת התראה נוספת ל-Telegram או ל-`Kafka` עד תום ה-`cooldown`.

#### Scenario: Recovery emits single cleared-degraded notification
- **GIVEN** נשלחה התראת `degraded` פעילה
- **WHEN** דגימה חדשה מצליחה והדוגם חוזר למצב `running` (או `offline_fallback`)
- **THEN** `degraded_since` מתאפס, ונשלחת הודעת התאוששות יחידה עם `recovered: true` ו-`degraded_duration_seconds`.

### Requirement: Backward compatibility for Phase 44 endpoints and MCP tool #90
המערכת SHALL לשמור על תאימות לאחור מלאה עבור כל נתיבי `/api/v1/oref/*` הקיימים (`status`, `active`, `history`, `subscriptions`) ועבור כלי `MCP` `#90` (`oref_alerts_ops`) — שדות חדשים יתווספו כתוספת אופציונלית בלבד ללא שינוי או הסרה של שדות קיימים.

#### Scenario: Existing Phase 44 API and MCP consumers keep working unchanged
- **WHEN** לקוח Phase 44 קיים קורא ל-`GET /api/v1/oref/active`, `GET /api/v1/oref/status`, `GET /api/v1/oref/subscriptions` או ל-`oref_alerts_ops(action="active")`
- **THEN** כל שדות Phase 44 (`id`, `cat`, `title`, `desc`, `cities`, `alert_date`, `untrusted_data`, `source`, `poller_state`, `mode`, `safety_disclaimer`) ממשיכים להיות מוחזרים באותם טיפוסים וערכי HTTP, והבדיקות הקיימות ב-`tests/` עוברות ללא שינוי שובר.

#### Scenario: Error contract maps deterministic HTTP statuses
- **WHEN** מתרחשת שגיאת ולידציה, הרשאה, אבטחה, מאגר נתונים, קצב או שירות חיצוני
- **THEN** השירות מחזיר JSON אחיד (`ok: false`, `error_code`, `message`, `safety_disclaimer`) לפי מיפוי הסטטוס הקנוני: `OREF_INVALID_INPUT`=`400`, `FORBIDDEN`=`403`, `OREF_SOURCE_DENIED`=`403`, `OREF_WEBHOOK_DENIED`=`403`, `OREF_SHELTER_SOURCE_DENIED`=`403`, `OREF_DB_READONLY_VIOLATION`=`403`, `OREF_HITL_REJECTED`=`403`, `OREF_PROFILE_NOT_FOUND`=`404`, `OREF_DRILL_RATE_LIMITED`=`429`, `OREF_WEBHOOK_FAILED`=`502`, `OREF_UPSTREAM_UNAVAILABLE`=`503`, `OREF_SHELTER_UPSTREAM_UNAVAILABLE`=`503`, `OREF_KAFKA_UNAVAILABLE`=`503`, `OREF_DB_TIMEOUT`=`504`.

### Requirement: Security, untrusted data wrapping, RBAC, PII masking, and safety disclaimer
המערכת SHALL לאכוף עטיפת `<untrusted_data source="oref_alerts">` על כל טקסט חיצוני, `RBAC` קשיח על פעולות כתיבה/פרופילים/תרגיל, מיסוך `PII` וסודות בלוגים ובמטריקות (`chat_id`, טוקנים, כתובות פרטיות), הכללת `safety_disclaimer` בכל פלט, ואי-דליפת סודות ל-Git.

#### Scenario: Prompt injection and closing tags escaped in external payloads
- **WHEN** התראה חיצונית או רשומת מקלט מ-`data.gov.il` מכילה הוראות הזרקת פרומפט או תגית סוגרת `</untrusted_data>`
- **THEN** התגית הסוגרת מנוטרלת ל-`&lt;/untrusted_data&gt;` והטקסט כולו עטוף בתוך `<untrusted_data source="oref_alerts">` (או `data_gov_il`).

#### Scenario: PII and secrets masked in logs, SSE, and API responses
- **WHEN** נרשם לוג, משודר אירוע SSE או מוחזרת שגיאת webhook/פרופיל
- **THEN** `OREF_WEBHOOK_TOKEN` לעולם אינו מופיע בלוגים או בתגובות HTTP, ו-`chat_id` מוצג ממוסך (`****1234`) ב-SSE ובלוגים.

#### Scenario: End-to-end Acceptance Criteria verified deterministically
- **WHEN** מריצים את מערך האימותים ב-`CI` (ללא רשת חיצונית ובמצב `offline_fallback`)
- **THEN** מתקיימים כל קריטריוני הקבלה: (1) `pytest` עבור `oref-alerts-v2` וכל בדיקות `tests/` הקיימות עוברות בירוק; (2) `evals.runner --mode deterministic --strict` ו-`ruff check .` עוברים ללא שגיאות; (3) `scripts/check_line_limits.py` מאשר `<= 200` שורות לכל מודול Python חדש; (4) `git diff --name-only app/` ריק; (5) `openspec validate oref-alerts-v2 --strict` עובר בהצלחה; (6) אין סודות או `.env` בקבצים ששונו.

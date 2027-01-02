# oref-alerts-v3 Specification

## Purpose

מרחיב את מערך ההתרעות המבצעי של פיקוד העורף (`oref-alerts-v3`, Phase 47) בשכבת תגובה ואינטראקציה מלאה — ניווט מהיר למקלטים, צ'ק-אין משפחתי, `Geofencing` זמני, חלון `TopMost` ושחזור `all_clear` ב-Windows, הכרזה קולית ב-`voice-pwa`, סצנות `Home Assistant`, הגנה על פגישות דרך `HITL`, ניטור נסיעה ונתב"ג, מפת `SVG` ו-`Heatmap` בדשבורד, הנחיות התגוננות `Offline`, מצב `Replay` והרחבת כלי `MCP` `#90`.

## Requirements

### Requirement: Telegram shelter lookup and navigation links
המערכת SHALL לחשוף פקודת `/oref shelter [city]` וכפתור `מקלט קרוב` (`oref_shelter:`) בהתראות פעילות, המושכים מקלטים סמוכים מ-`GET /api/v1/lifeops/shelters` בקריאה בלבד ומחזירים מרחק, נגישות וקישורי `HTTPS` בטוחים לניווט (`Google Maps` / `Waze`).

#### Scenario: Shelter command returns nearest accessible shelters with navigation links
- **GIVEN** שירות `israel_lifeops_service` זמין במצב `live` או `offline_fallback`
- **WHEN** משתמש שולח `/oref shelter תל אביב` או לוחץ על כפתור `oref_shelter:` בהתראה פעילה
- **THEN** מוחזר כרטיס HTML בטוח מ-`XSS` הכולל עד 3 מקלטים עם מרחק (`distance_m`), סטטוס נגישות, קישורי `https://www.google.com/maps/dir/?api=1&destination={lat},{lng}` ו-`https://waze.com/ul?ll={lat},{lng}&navigate=yes`, ו-`safety_disclaimer`.

#### Scenario: Upstream shelters service unavailable degrades safely
- **WHEN** `israel_lifeops_service` מחזיר שגיאה או timeout מעל `4s`
- **THEN** נשלחת הודעת שגיאה ברורה עם קישור לפורטל `https://www.oref.org.il` מבלי לחסום את שליחת ההתרעה הראשית.

### Requirement: Family safe check-in workflow with PII masking
המערכת SHALL לספק ניהול סשן צ'ק-אין משפחתי (`POST /api/v1/oref/checkins`, `POST /api/v1/oref/checkins/{session_id}/respond`, `GET /api/v1/oref/checkins/{session_id}`) ופקודת `/oref checkin` עם כפתורי `אני בממ"ד` (`in_shelter`), `אני בטוח` (`safe`) ו-`זקוק לעזרה` (`need_help`).

#### Scenario: Check-in session created and participant responds via callback
- **GIVEN** משתמש עם תפקיד `operator`/`developer`/`admin` יוצר סשן עבור `chat_id` ו-`tenant_id`
- **WHEN** משתתף לוחץ על `oref_chk:<session_id>:safe` או שולח `POST /api/v1/oref/checkins/{session_id}/respond`
- **THEN** התגובה נשמרת בסשן, מוחזר סיכום ספירה (`counts: {"safe": 1, "in_shelter": 0, "need_help": 0, "pending": ...}`), ומזהי `user_id`/`chat_id` מוצגים ממוסכים (`****1234`) בלבד.

#### Scenario: Cross-tenant or missing check-in returns 404
- **WHEN** מתבצעת גישה ל-`session_id` שאינו קיים או שייך ל-`tenant_id` אחר
- **THEN** השירות מחזיר `404 Not Found` עם `{"ok": false, "error_code": "OREF_CHECKIN_NOT_FOUND"}` ו-`safety_disclaimer`.

### Requirement: Temporary TTL-bounded geofencing override
המערכת SHALL לתמוך בעקיפת יישובים זמנית (`POST /api/v1/oref/geofence`, `GET /api/v1/oref/geofence/{chat_id}`, `DELETE /api/v1/oref/geofence/{chat_id}`) עם `TTL` מוגדר (`1` עד `24` שעות, ברירת מחדל `4h`) לפי עיר או קואורדינטה חד-פעמית בגבולות ישראל ללא שמירת היסטוריית GPS.

#### Scenario: One-time coordinates resolve to nearest zone with TTL
- **GIVEN** בקשה מאומתת עם תפקיד כתיבה ו-`lat`/`lng` בתחומי ישראל (`29.0..33.6`, `34.0..36.0`) ו-`ttl_hours: 4`
- **WHEN** נשלחת בקשת `POST /api/v1/oref/geofence`
- **THEN** המערכת ממפה לאזור ההתרעה הקרוב ב-`oref_zones_data`, שומרת רק את שם היישוב ומועד התפוגה (`expires_at`) ללא שמירת `lat`/`lng` בהיסטוריה, ומחזירה `201 Created`.

#### Scenario: Out-of-bounds coordinates or invalid TTL rejected
- **WHEN** נשלחים קואורדינטות מחוץ לישראל או `ttl_hours > 24`
- **THEN** השירות מחזיר `400 Bad Request` עם `{"ok": false, "error_code": "OREF_INVALID_INPUT"}` ו-`safety_disclaimer`.

### Requirement: Windows TopMost shelter overlay and all-clear restore
המערכת SHALL להרחיב את `services/local_pc_bridge/shelter_router.py` לתמיכה אופציונלית ב-`overlay_countdown: true` (חלון `TopMost` מובנה בסביבת Windows כש-`PC_SHELTER_LIVE_OS=true`) ולהוסיף `POST /pc/shelter/restore` לביטול השתקה, החזרת `focus_guard` וסגירת החלון ב-`all_clear`.

#### Scenario: Opt-in critical alert activates overlay and all-clear restores state
- **GIVEN** `OREF_SHELTER_MACRO_ENABLED=true` וסשן מקלט פעיל ב-`local_pc_bridge`
- **WHEN** מתקבל `oref.alert.cleared` וקורא ל-`POST /pc/shelter/restore`
- **THEN** מוחזר `{"ok": true, "restored": true, "actions": {"unmute_media": ..., "resume_focus_guard": ..., "close_overlay": ...}}` ומצב `activated` מתאפס בבטחה.

#### Scenario: Mock and dry-run modes never touch OS windows or audio
- **WHEN** `dry_run: true` או `PC_SHELTER_LIVE_OS` כבוי (או תחת `pytest`)
- **THEN** הפעולות מדווחות במצב `dry_run`/`mock` בלבד ללא קריאה ל-`ctypes` או `tkinter`.

### Requirement: Voice PWA live status and hands-free Hebrew speech output
המערכת SHALL לחשוף `GET /api/v1/oref/voice-status` המחזיר טקסט עברי תמציתי להקראה (`speech_text`), מצב איום, זמן מיגון ושניות שנותרו, ולספק מודול `web/voice-pwa/oref_voice.js` ללא `CDN` חיצוני עם שאילתות קוליות מהירות.

#### Scenario: Voice status returns concise Hebrew speech payload
- **GIVEN** התראה פעילה או מצב שגרה ב-`oref-alerts-service`
- **WHEN** נקראת `GET /api/v1/oref/voice-status?city=תל%20אביב`
- **THEN** מוחזר JSON עם `active`, `threat_category`, `migun_seconds`, `remaining_seconds`, `speech_text`, `safety_disclaimer` ו-`untrusted_data`.

### Requirement: Threat-specific Home Assistant scenes under SSRF guard
המערכת SHALL להרחיב את פלט ה-webhook ב-`oref_ha_webhook.py` באופן תואם לאחור עם `scene_hint`, `recommended_actions` ו-`previous_scene_restore`, תחת אותה חסימת `SSRF`, `HTTPS allowlist` ו-`OREF_WEBHOOK_ENABLED=false` כברירת מחדל.

#### Scenario: Rocket alert and all-clear emit distinct Home Assistant scene hints
- **GIVEN** `OREF_WEBHOOK_ENABLED=true` ויעד `HTTPS` מורשה ב-`OREF_WEBHOOK_ALLOWLIST`
- **WHEN** נשלחים אירועי `pre_alert`, `rockets` ו-`all_clear`
- **THEN** הפלט כולל `scene_hint` מתאים (`pre_alert_amber`, `critical_shelter_red`, `all_clear_green`), `recommended_actions`, ו-`previous_scene_restore: true` עבור `all_clear`, ללא דליפת `OREF_WEBHOOK_TOKEN`.

### Requirement: HITL-gated meeting pause notification during active alerts
המערכת SHALL לספק `POST /api/v1/oref/meeting-pause-proposal` המייצר הצעת `HITL v2` מסוג `oref_notify_meeting_pause` (`risk_level: "MEDIUM"`, `allow_auto_approve: false`) כאשר אזעקה קריטית חופפת לפגישה פעילה, ללא שליחה אוטומטית למשתתפים ללא אישור מפורש.

#### Scenario: Active meeting overlap generates HITL proposal without sending message
- **GIVEN** משתמש עם תפקיד `operator`/`developer`/`admin` ופגישה פעילה החופפת להתראה קריטית
- **WHEN** נקראת `POST /api/v1/oref/meeting-pause-proposal`
- **THEN** מוחזר `{"ok": true, "executed_write": false, "hitl_action_type": "oref_notify_meeting_pause", "risk_level": "MEDIUM", "message": "pending_hitl", "draft_message_he": ...}`.

#### Scenario: Pre-alert does not generate meeting pause proposal
- **WHEN** סוג האיום הוא `pre_alert` או `all_clear`
- **THEN** מוחזר `{"ok": true, "skipped": true, "reason": "non_critical_alert", "executed_write": false}`.

### Requirement: Drive corridor and Ben-Gurion airport alert monitoring
המערכת SHALL לחשוף `GET /api/v1/oref/corridor` ופקודת `/oref corridor [cities]` המנתחים התראות ב-`60` הדקות האחרונות (ללא תרגילים) לאורך נתיב נסיעה ובמתחם `נתב"ג` (`לוד`, `איירפורט סיטי`, `נתב"ג`).

#### Scenario: Corridor check flags airport and route risk level
- **GIVEN** היסטוריית התראות הכוללת אזעקה ב-`לוד` ב-30 הדקות האחרונות
- **WHEN** נקראת `GET /api/v1/oref/corridor?cities=תל%20אביב,ירושלים&include_airport=true`
- **THEN** מוחזר `corridor_risk` (`clear`/`elevated`/`active`), `airport_status`, `matched_route_cities`, `guidance_he`, `untrusted_data` ו-`safety_disclaimer`.

### Requirement: Offline interactive SVG map and historical heatmap in Control Plane
המערכת SHALL לכלול את `web/control-plane/oref_map_panel.js` המציג מפת ישראל אינטראקטיבית ב-`SVG` מקומי (ללא `CDN` חיצוני, בניית `DOM` בטוחה מ-`XSS`) עם שכבת `Heatmap`, פילטרים לפי `threat_category`, `profile_id` ו-`days` (`7`/`30`), ותצוגת `quietest_hours` מתוך `/api/v1/oref/stats`.

#### Scenario: Stats endpoint includes quietest hours metadata
- **WHEN** נקראת `GET /api/v1/oref/stats?days=30`
- **THEN** התשובה התואמת לאחור כוללת בנוסף שדה `quietest_hours` (רשימת השעות עם מספר ההתראות הנמוך ביותר) ללא שבירת שדות Phase 45.

#### Scenario: Map panel filters zones without external network fetches
- **WHEN** משתמש משנה פילטר קטגוריה או טווח `days` בדשבורד
- **THEN** צבעי האזורים והסמנים מתעדכנים ב-`SVG` המקומי בלבד דרך `createElementNS` ו-`textContent` ללא שימוש ב-`innerHTML`.

### Requirement: Offline threat-specific safety playbook cards
המערכת SHALL לספק מאגר סטטי `shared/oref_playbooks_data.py`, נקודת קצה `GET /api/v1/oref/playbooks` ופקודת `/oref playbook [category]` המחזירים 2–3 צעדי התגוננות קצרים ומדויקים בעברית לכל `ThreatCategory` וקישור ל-`https://www.oref.org.il`.

#### Scenario: Playbook lookup returns structured defense steps
- **WHEN** נקראת `GET /api/v1/oref/playbooks?category=earthquake` או `/oref playbook earthquake`
- **THEN** מוחזר `{"ok": true, "category": "earthquake", "title_he": ..., "steps_he": [...], "official_url": "https://www.oref.org.il", "safety_disclaimer": ...}`.

### Requirement: Deterministic replay simulation mode for UI and debounce testing
המערכת SHALL לחשוף `POST /api/v1/oref/replay` המוגבל לתפקידי כתיבה ולקצב מקסימלי של `3` הרצות ב-`60s` ל-`tenant_id`, המדמה תרחישים קבועים מראש (`rockets_wave`, `uav_north`, `earthquake`, `pre_alert_to_all_clear`) כשכל האירועים מסומנים `is_drill: true` ו-`source: "replay"` ומוחרגים מסטטיסטיקות אמת.

#### Scenario: Replay emits drill-tagged scenario events without polluting stats
- **GIVEN** משתמש `operator` שולח `POST /api/v1/oref/replay` עם `{"scenario": "rockets_wave", "city": "תל אביב"}`
- **WHEN** התרחיש מופעל
- **THEN** מוחזר `200 OK` עם `is_drill: true`, `source: "replay"`, רשימת שלבים (`events_emitted`) ו-`safety_disclaimer`, ושאילתת `/api/v1/oref/stats` ללא `include_drills=true` אינה כוללת את האירועים.

#### Scenario: Unknown scenario or rate-limit overflow rejected deterministically
- **WHEN** נשלח תרחיש לא מוכר או יותר מ-3 בקשות `replay` בתוך `60s` לאותו `tenant_id`
- **THEN** מוחזר `400 OREF_INVALID_INPUT` או `429 OREF_REPLAY_RATE_LIMITED` בהתאמה.

### Requirement: Backward-compatible MCP tool #90 read-only v3 actions
המערכת SHALL להרחיב את כלי `MCP` `#90` (`oref_alerts_ops`) בפעולות קריאה בלבד (`playbooks`, `corridor`, `checkin_status`) תחת אותו `RBAC`, עטיפת `untrusted_data` ו-`safety_disclaimer`, ללא שינוי בפעולות Phase 44/45 הקיימות.

#### Scenario: Viewer runs new read-only v3 MCP actions
- **WHEN** משתמש `viewer` קורא ל-`oref_alerts_ops` עם `action="playbooks"` או `action="corridor"` או `action="checkin_status"`
- **THEN** הכלי מחזיר `ok: true`, `read_only: true`, `executed_write: false`, `untrusted_data` ו-`safety_disclaimer`.

### Requirement: Deterministic error contract, RBAC, and zero legacy app edits
המערכת SHALL לשמור על מיפוי קודי שגיאה דטרמיניסטי (`OREF_CHECKIN_NOT_FOUND=404`, `OREF_REPLAY_RATE_LIMITED=429`, `OREF_MEETING_FORBIDDEN=403`), לאכוף תקרת `200` שורות לכל מודול Python חדש, להשאיר את `app/` ללא שינוי, ולאכוף עטיפת `untrusted_data` ו-`safety_disclaimer` בכל פלט.

#### Scenario: Error codes map cleanly and CI gates pass
- **WHEN** מופעלים `scripts/check_line_limits.py`, `ruff check .`, `pytest tests/ -v`, `evals.runner --mode deterministic --strict` ו-`openspec validate oref-alerts-v3 --strict`
- **THEN** כל השערים עוברים בקוד יציאה `0` ו-`git diff --name-only app/` ריק.

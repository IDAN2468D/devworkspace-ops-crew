# Tasks

## 1. סכמות, קודי שגיאה והנחיות התגוננות `Offline`

- [x] 1.1 ליצור את `shared/schemas_phase47_oref.py` (מודולי `CheckIn`, `Geofence`, `Corridor`, `Replay`, `VoiceStatus`, `THREAT_SCENE_MAP`, קודי שגיאה ומיפוי HTTP) ולבדוק עמידה בתקרת שורות — אימות: `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`
- [x] 1.2 ליצור את `shared/oref_playbooks_data.py` עם כרטיסי התגוננות בעברית לכל `ThreatCategory` וקישור ל-`https://www.oref.org.il`, ולוודא כיסוי מלא בבדיקה — אימות: `cmd /c uvx ruff check shared/schemas_phase47_oref.py shared/oref_playbooks_data.py`

## 2. שירות `oref-alerts-service` — `Check-ins`, `Geofencing`, `Corridor`, `Voice`, `Playbooks`, `Replay` ו-`quietest_hours`

- [x] 2.1 ליצור את `services/oref_alerts_service/v3_store.py` (`checkins` מבודדי-`tenant` עם מיסוך PII, `geofence` עם `TTL` ללא שמירת GPS, ו-rate limit ל-`replay`) ולבדוק `ruff` ותקרת שורות — אימות: `cmd /c uvx ruff check services/oref_alerts_service/v3_store.py`
- [x] 2.2 ליצור את `services/oref_alerts_service/v3_corridor.py` (מסדרון נסיעה, אזור `נתב"ג`/`לוד`, `quietest_hours` ו-`voice-status` עברי) ולעדכן את `storage_ro.py` בשדה `quietest_hours` אופציונלי — אימות: `cmd /c uvx ruff check services/oref_alerts_service/v3_corridor.py services/oref_alerts_service/storage_ro.py`
- [x] 2.3 ליצור את `services/oref_alerts_service/v3_router.py` ולחבר אותו בשורה אחת ב-`services/oref_alerts_service/main.py` (עד `200` שורות) — אימות: `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`
- [x] 2.4 לכתוב `tests/test_oref_v3_api.py` (בדיקות ל-`playbooks`, `checkins`, `geofence` + bounds, `corridor` + `נתב"ג`, `voice-status`, `replay` + rate limit והחרגה מ-`stats`, `stats.quietest_hours`) — אימות: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_oref_v3_api.py -v`

## 3. טלגרם (`shelter`, `checkin`, `geo`, `corridor`, `playbook`) וקישורי ניווט

- [x] 3.1 ליצור את `services/notification_service/services/oref_v3_commands.py` (קישורי Google Maps/Waze, HTML בטוח מ-`XSS`, קריאה ל-`GET /api/v1/lifeops/shelters` עם timeout, ותתי-פקודות `v3`) — אימות: `cmd /c uvx ruff check services/notification_service/services/oref_v3_commands.py`
- [x] 3.2 לחבר את `oref_v3_commands.py` וכפתור `מקלט קרוב` ב-`services/notification_service/services/oref_commands.py`, ולהוסיף קידומות `oref_shelter:` ו-`oref_chk:` ב-`services/notification_service/routers/telegram_callbacks.py` — אימות: `cmd /c uvx ruff check services/notification_service/services/oref_commands.py services/notification_service/routers/telegram_callbacks.py`
- [x] 3.3 לכתוב `tests/test_oref_v3_telegram.py` (כולל סירוב `fallback` כש-`shelters` לא זמין, מיסוך `user_id`/`chat_id`, ו-escaping נגד `XSS`) — אימות: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_oref_v3_telegram.py -v`

## 4. `PC Bridge TopMost Overlay`, `Home Assistant Scenes`, `Meeting Guard HITL` ו-`MCP #90`

- [x] 4.1 ליצור את `services/local_pc_bridge/shelter_overlay.py` ולחבר `overlay_countdown` ו-`POST /pc/shelter/restore` ב-`services/local_pc_bridge/shelter_router.py` (ללא מגע ב-OS תחת `pytest` או `dry_run`) — אימות: `cmd /c uvx ruff check services/local_pc_bridge/shelter_overlay.py services/local_pc_bridge/shelter_router.py`
- [x] 4.2 להרחיב את `services/notification_service/services/oref_ha_webhook.py` עם `scene_hint`, `recommended_actions` ו-`previous_scene_restore`, ולחבר שחזור `all_clear` לא-חוסם ב-`services/notification_service/services/oref_event_handler.py` — אימות: `cmd /c uvx ruff check services/notification_service/services/oref_ha_webhook.py services/notification_service/services/oref_event_handler.py`
- [x] 4.3 ליצור את `services/notification_service/services/oref_meeting_guard.py`, את `services/hitl_service/handlers_phase47_oref.py`, ולרשום `oref_notify_meeting_pause` (`MEDIUM`, `allow_auto_approve: false`) ב-`handlers.py` וב-`policies.yaml` — אימות: `cmd /c uvx ruff check services/notification_service/services/oref_meeting_guard.py services/hitl_service/handlers_phase47_oref.py services/hitl_service/handlers.py`
- [x] 4.4 ליצור את `services/mcp_server_service/tools_oref_v3.py` ולהרחיב את `services/mcp_server_service/tools_oref_alerts.py` בפעולות קריאה בלבד (`playbooks`, `corridor`, `checkin_status`) — אימות: `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py`
- [x] 4.5 לכתוב `tests/test_oref_v3_integrations.py` (בדיקות `overlay`/`restore`, סצנות `HA` ו-`SSRF`, `meeting_guard` + `HITL`, ו-`MCP #90` v3 actions) — אימות: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_oref_v3_integrations.py -v`

## 5. ממשקי `Control Plane` (`SVG` + `Heatmap`), `Voice PWA` ו-`Evals`

- [x] 5.1 לעדכן את `services/api_gateway/command_center_oref.py` לשמירת שדות מטא-דאטה (`is_drill`, `source`, `quietest_hours`) וליצור את `web/control-plane/oref_map_panel.js` (מפת `SVG` מקומית ללא `CDN`, ללא `innerHTML`, עם פילטרים ו-`quietest_hours`) ולשלב ב-`web/control-plane/index.html` ו-`styles.css` — אימות: `cmd /c uvx ruff check services/api_gateway/command_center_oref.py`
- [x] 5.2 ליצור את `web/voice-pwa/oref_voice.js` ולשלב ב-`web/voice-pwa/index.html` (ללא `CDN` חיצוני) לחיבור ל-`/api/v1/oref/voice-status` והקראת הנחיות קוליות — אימות: בדיקת `Select-String` לאי-קיום `innerHTML` או URL של `CDN` חיצוני ב-`web/control-plane/oref_map_panel.js` ו-`web/voice-pwa/oref_voice.js`
- [x] 5.3 ליצור את `evals/oref_alerts_v3.py` ולהריץ הערכות דטרמיניסטיות — אימות: `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`

## 6. אימות מערכתי וסגירה

- [x] 6.1 להריץ את כל שערי האימות של `AGENTS.md`: `ruff`, `pytest`, `evals`, `check_line_limits.py`, `docker compose config -q`, `openspec validate oref-alerts-v3 --strict`, ולוודא ש-`git diff --name-only app/` ריק וללא `.env`/`secrets/` — אימות: `cmd /c uvx ruff check .` && `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v` && `cmd /c uv run --with-requirements requirements.txt python scripts/check_line_limits.py` && `cmd /c docker compose config -q` && `openspec validate oref-alerts-v3 --strict`

## Workflow follow-up

- לאחר אישור ואימות `PR`, להעביר את `oref-alerts-v3` ל-archive (`openspec/specs/`) ולעדכן שורת סיכום ב-`docs/STATE.md`.
- להריץ את שער סיום הפיצ'ר (`Context7` / `CodeRabbit` / PR מעל ענף פיצ'ר נקי).

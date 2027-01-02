# Design: Phase 45 — Pikud HaOref Alerts v2 (`oref-alerts-v2`)

## Context

מצב נוכחי (שלב 44, `openspec/changes/oref-alerts-mcp/`): קיים שירות `services/oref_alerts_service/` (פורט `8017`) המבצע דגימת `HTTP` עם `ID dedup` ומצב `offline_fallback`, שומר רשימת מנויים גלובלית ב-`SQLite` ושולח התראה ישירות ב-`HTTP POST` אל `/api/v1/notifications/test`. קבצי ליבה רבים כבר נושקים לתקרת `200` השורות הנאכפת על-ידי `scripts/check_line_limits.py` על `services/`, `shared/` ו-`evals/`:
- `services/oref_alerts_service/poller.py` (`197` LOC)
- `services/notification_service/services/oref_commands.py` (`199` LOC)
- `services/notification_service/routers/telegram.py` (`200` LOC — בנוסף, `oref_cmd:` חסר כרגע ב-tuple של ה-webhook בשורה `177`, למרות שקיים ב-`telegram_polling.py:65`)
- `services/notification_service/services/oref_map.py` (`180` LOC)
- `services/mcp_server_service/tools_oref_alerts.py` (`195` LOC)
- `services/hitl_service/handlers.py` (`192` LOC)
- `services/local_pc_bridge/main.py` (`192` LOC)
- `services/israel_lifeops_service/main.py` (`194` LOC)
- `shared/events_topics.py` (`196` LOC), `shared/rbac_matrix.py` (`195` LOC)
- `services/audit_service/main.py` (`199` LOC — כבר מאזין אוטומטית ל-`ALL_TOPICS`)

בנוסף, `services/oref_alerts_service/requirements.txt` כולל כיום רק 5 חבילות בסיס (ללא `aiokafka`, `sqlalchemy`, `psycopg[binary]`), ו-`services/oref_alerts_service/Dockerfile` מעתיק רק `shared/__init__.py` ו-`shared/schemas_phase44_oref.py`. לרקע ולמטרות העסקיות ראה `openspec/changes/oref-alerts-v2/proposal.md`.

## Goals / Non-Goals

**Goals:**
- ארכיטקטורה מונחית-אירועים מעל `Kafka` (`oref.alert.triggered`, `oref.alert.cleared`, `oref.poller.degraded`) עם fallback מבוקר כש-`KAFKA_ENABLED=false`.
- שמירה על תקרת `<= 200` LOC לכל קובץ `Python` חדש או מעודכן תחת `services/`, `shared/` ו-`evals/` באמצעות פיצול מודולרי מפורש לפני הוספת לוגיקה.
- תאימות לאחור מלאה ל-`/api/v1/oref/*`, לכלי `MCP` `#90` (`oref_alerts_ops`), ל-`POST /api/v1/notifications/test` ול-`tests/test_oref_*.py`.
- הפרדה למסלולי יישום מקביליים ללא חפיפת קבצים (`zero file collisions`) עבור שלב ה-apply.

**Non-Goals:**
- ללא כל שינוי תחת המונוליט המורשת `app/`.
- ללא תלות חובה ב-`matplotlib`, `python-bidi` או פונטים חיצוניים להפעלת בדיקות או רינדור בסיסי.
- ללא חשיפה ישירה של `local-pc-bridge` (`127.0.0.1:8787`) ל-`Kafka` או לרשת חיצונית — תקשורת מתבצעת רק דרך `notification-service` בחתימת `HMAC`.
- ללא proxies/VPN עוקפי geo-blocking וללא שמירת סודות/טוקנים ב-Git.

## Architecture Diagram

```mermaid
flowchart LR
    OREF["www.oref.org.il (HTTPS Allowlist)"] --> SVC["oref-alerts-service (:8017)\npoller + debounce + degraded_monitor"]
    SVC --> DB[("SQLite / PostgreSQL\noref_db (RO Guard)")]
    SVC -- "oref.alert.triggered\noref.alert.cleared\noref.poller.degraded" --> KAFKA["Apache Kafka (KRaft)"]
    SVC -. "Fallback HTTP (only if Kafka disabled/down\n& OREF_DIRECT_NOTIFY_FALLBACK=true)" .-> NOTIF

    KAFKA --> NOTIF["notification-service (:8007)\nprofiles + countdown + /oref stats\n+ /oref test + /briefing + /macro"]
    KAFKA --> AUDIT["audit-service (:8009)\n(ALL_TOPICS auto-ingest)"]
    NOTIF -- "Telegram Bot API\nsendMessage / editMessageText / sendPhoto" --> TG["Telegram"]
    NOTIF -- "Opt-in HMAC loopback" --> PCB["local-pc-bridge (:8787)\nshelter_router + focus_guard pause"]
    NOTIF -- "Opt-in HTTPS SSRF Allowlist" --> HA["Home Assistant / Webhook"]

    GW["api-gateway (:8000)\ncommand_center_sse + command_center_oref"] -- "GET /api/v1/oref/*" --> SVC
    GW -- "SSE stream (metadata only)" --> UI["web/control-plane/\noref_panel.js"]

    MCP["mcp-server-service (:8008)\nTool #90 oref_alerts_ops"] -- "Read" --> SVC
    MCP -- "HITL v2 proposal" --> HITL["hitl-service (:8002)\nhandlers_phase45_oref"]
    HITL -- "Approved POST/DELETE\n/api/v1/oref/subscriptions" --> SVC

    LIFE["israel-lifeops-service (:8013)\nshelters_router"] -- "Read-Only HTTPS" --> DGOV["data.gov.il (+ offline fallback)"]
    NOTIF -- "GET /api/v1/lifeops/shelters" --> LIFE
```

הערה: `api-gateway` מושך snapshot מטא-דאטה בלבד מ-`oref-alerts-service` עבור זרם ה-`SSE` הקיים (`/api/v1/command-center/stream`) כדי לא לשכפל צרכן `Kafka` בתוך תהליך ה-gateway, בעוד `notification-service` ו-`audit-service` צורכים את האירועים ישירות מ-`Kafka`.

## Key Splits Required for `<= 200` LOC Ceiling

לפני הרחבת לוגיקה, הקבצים הבאים **חייבים** פיצול למודולי עזר ייעודיים:
1. `services/oref_alerts_service/poller.py` (`197` → `~155` LOC): חילוץ `debounce.py`, `storage.py`, `storage_ro.py`, `kafka_publisher.py`, `degraded_monitor.py`.
2. `services/notification_service/services/oref_commands.py` (`199` → `~160` LOC): חילוץ `oref_profiles.py`, `oref_countdown.py`, `oref_stats.py`, `oref_drill.py`.
3. `services/notification_service/routers/telegram.py` (`200` → `~160` LOC): חילוץ ניתוב `callback_query` אל `telegram_callbacks.py` (ותיקון השמטת `oref_cmd:` ב-webhook).
4. `services/notification_service/services/oref_map.py` (`180` → `~150` LOC): חילוץ פונקציות RTL, צבעי איום ו-`auto-zoom bbox` אל `oref_map_render.py`.
5. `services/mcp_server_service/tools_oref_alerts.py` (`195` → `~155` LOC): חילוץ `InMemoryOrefAlertsClient` ו-`HttpOrefAlertsClient` אל `tools_oref_clients.py`.
6. `shared/events_topics.py` (`196` → `~199` LOC) ו-`shared/rbac_matrix.py` (`195` → `~199` LOC): שמירת קבועי Phase 45 בקבצי `shared/events_topics_phase45_oref.py` ו-`shared/rbac_phase45_oref.py` וייבוא/איחוד קצר בלבד (בדומה לתבנית `phase35`).

## File-by-File Change Map & Parallel Tracks

החלוקה הבאה מבטיחה **אפס חפיפת קבצים** בין מסלולים מקביליים. סדר תלות: `Track 0` תחילה ← `Tracks A–F` במקביל ← `Track G` (תשתית, אימות ו-evals).

### Track 0 — Shared Contracts & Registries
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `shared/schemas_phase45_oref.py` | NEW | 0 | ~165 | סכמות Pydantic v2: `cat` mapping (`pre-alert`, `all-clear`), `migun_seconds`, debounce batch, subscription profiles, Kafka payloads, stats, shelters, HA webhook, errors |
| `shared/oref_zones_data.py` | NEW | 0 | ~185 | מאגר מורחב של אזורי התרעה/יישובים בישראל + קואורדינטות (השלמה ל-`shared/oref_map_coords.py` ללא שבירתו) |
| `shared/oref_migun_data.py` | NEW | 0 | ~140 | טבלת `migun` (שניות הגעה למרחב מוגן לפי יישוב/אזור) ו-`resolve_migun_seconds()` |
| `shared/events_topics_phase45_oref.py` | NEW | 0 | ~30 | קבועי `TOPIC_OREF_ALERT_TRIGGERED`, `TOPIC_OREF_ALERT_CLEARED`, `TOPIC_OREF_POLLER_DEGRADED` |
| `shared/events_topics.py` | MOD | 196 | ~199 | ייבוא וצירוף `PHASE45_OREF_TOPICS` ל-`ALL_TOPICS` (מזין אוטומטית את `audit-service`) |
| `shared/rbac_phase45_oref.py` | NEW | 0 | ~35 | הרשאות RBAC ופעולות HITL ל-`oref_subscribe_city`, `oref_unsubscribe_city`, `oref_alerts_ops` |
| `shared/rbac_matrix.py` | MOD | 195 | ~199 | איחוד סטים מתוך `rbac_phase45_oref.py` (בתבנית `rbac_phase35.py`) |

### Track A — `services/oref_alerts_service/`
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `services/oref_alerts_service/config.py` | MOD | 34 | ~70 | הוספת `oref_database_url`, `kafka_enabled`, `kafka_bootstrap_servers`, `oref_debounce_seconds`, `oref_degraded_alert_seconds`, `oref_degraded_cooldown_seconds`, `oref_direct_notify_fallback` |
| `services/oref_alerts_service/client.py` | MOD | 141 | ~165 | העשרת `OrefAlert` ב-`threat_category` (`cat`), `migun_seconds`, זיהוי `pre_alert` / `pre_alert_update` / `all_clear` |
| `services/oref_alerts_service/debounce.py` | NEW | 0 | ~110 | `MultiWaveDebouncer` (חלון `5–10s`), איחוד גלים סמוכים ושמירת סדר קטגוריות |
| `services/oref_alerts_service/storage.py` | NEW | 0 | ~165 | שמירת היסטוריית התראות ופרופילי מנויים ב-`SQLite`/`PostgreSQL` (`sqlalchemy` 2.0) + DDL idempotent |
| `services/oref_alerts_service/storage_ro.py` | NEW | 0 | ~115 | `Read-Only DB Guard`: אכיפת `SELECT` בלבד, `LIMIT` כפוי ו-`timeout` (SQLite `progress_handler` / PG `statement_timeout`) עבור אגרגציית `/stats` |
| `services/oref_alerts_service/kafka_publisher.py` | NEW | 0 | ~105 | עטיפת `KafkaEventBus` לפרסום `oref.alert.*` ו-`oref.poller.degraded` עם fallback אופציונלי ל-`HTTP` |
| `services/oref_alerts_service/degraded_monitor.py` | NEW | 0 | ~85 | מעקב משך מצב `degraded > 60s` עם `cooldown` ואיפוס בהתאוששות |
| `services/oref_alerts_service/metrics.py` | MOD | 84 | ~140 | מדדי Prometheus חדשים (רשימה בסעיף Observability) |
| `services/oref_alerts_service/poller.py` | SPLIT+MOD | 197 | ~155 | תזמור רזה של `client` → `debounce` → `storage` → `kafka_publisher` → `degraded_monitor` |
| `services/oref_alerts_service/main.py` | MOD | 124 | ~185 | נתיבים חדשים: `/api/v1/oref/stats`, `/api/v1/oref/profiles` (`GET`/`POST`/`DELETE`), `/api/v1/oref/drill`, שמירת תאימות מלאה לקיימים + `lifespan` של `KafkaEventBus` |
| `services/oref_alerts_service/requirements.txt` | MOD | 5 | ~10 | הוספת `aiokafka>=0.12.0`, `sqlalchemy>=2.0.36`, `psycopg[binary]>=3.2.3` |
| `services/oref_alerts_service/Dockerfile` | MOD | 21 | ~30 | העתקת `shared/events*.py`, `shared/schemas*.py`, `shared/tracing.py`, `shared/oref_*.py` הנדרשים ל-`KafkaEventBus` ו-`Phase 45` |

### Track B — `services/notification_service/` (Telegram UX, Maps & Analytics)
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `services/notification_service/services/oref_commands.py` | SPLIT+MOD | 199 | ~160 | פקודות `/oref [status|active|map|history|cities|add|remove|stats|profile|test]` והאצלה למודולי העזר |
| `services/notification_service/services/oref_profiles.py` | NEW | 0 | ~130 | ניהול תת-פקודת `/oref profile` (בית/עבודה/הורים/ילדים), שעות שקט ועקיפת-שקט לפי `cat` |
| `services/notification_service/services/oref_countdown.py` | NEW | 0 | ~135 | ספירה לאחור חיה של `600s` ב-Telegram עם `editMessageText` (מרווח ברירת מחדל `15s` + כיבוד `429 Retry-After` + ביטול ב-`all_clear`) |
| `services/notification_service/services/oref_stats.py` | NEW | 0 | ~155 | לוגיקת `/oref stats`: שעות שיא, `weekly delta` ורינדור תרשים `PNG` ב-`Pillow` בלבד |
| `services/notification_service/services/oref_drill.py` | NEW | 0 | ~120 | `/oref test <city>`: סימולציית Multi-Wave + `all-clear` ומדידת `E2E latency` (`ms`) |
| `services/notification_service/services/oref_map_render.py` | NEW | 0 | ~145 | זיהוי פונט עברי + תמיכת `RTL` (`python-bidi` אופציונלי עם fallback לאנגלית), צבעים לפי `cat` ו-`auto-zoom bbox` |
| `services/notification_service/services/oref_map.py` | SPLIT+MOD | 180 | ~150 | הרכבת המפה ושליחת `sendPhoto` תוך האצלה ל-`oref_map_render.py` ושמירת חתימת `render_oref_map_png` קיימת |
| `services/notification_service/routers/telegram_callbacks.py` | NEW | 0 | ~130 | לוגיקת `callback_query` שחולצה מ-`telegram.py` (כולל תיקון `oref_cmd:` ו-`oref_prof:`) |
| `services/notification_service/routers/telegram.py` | SPLIT+MOD | 200 | ~155 | webhook רזה המאציל ל-`telegram_callbacks.py` |

### Track C — `services/notification_service/` (Kafka Consumer, HA, Briefing & Macro)
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `services/notification_service/config.py` | MOD | 64 | ~85 | הגדרות `oref_webhook_enabled`, `oref_webhook_url`, `oref_webhook_token`, `oref_webhook_allowlist`, `oref_shelter_macro_enabled`, `oref_alerts_service_url` |
| `services/notification_service/services/oref_event_handler.py` | NEW | 0 | ~155 | צריכת `oref.alert.triggered`, `oref.alert.cleared`, `oref.poller.degraded`; סינון לפי פרופילי מנויים וכללי שקט; הפעלת ספירה לאחור, מפה, קול, HA ו-shelter macro opt-in |
| `services/notification_service/services/oref_ha_webhook.py` | NEW | 0 | ~115 | יציאת Home Assistant / Webhook עם הגנת SSRF (`HTTPS` + `OREF_WEBHOOK_ALLOWLIST`, ללא redirects, חסימת `127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.169.254`, `::1`) וטוקן מ-`OREF_WEBHOOK_TOKEN` |
| `services/notification_service/services/oref_briefing_provider.py` | NEW | 0 | ~95 | ספק Read-Only להתראות לילה ומסלול עבור `/briefing morning|drive` עם `<untrusted_data>` ו-timeout |
| `services/notification_service/services/briefing_v2_aggregator.py` | MOD | 169 | ~182 | הוספת מקור `oref_alerts` לקריאה מקבילית ב-`_build_default_providers` |
| `services/notification_service/services/oref_shelter_macro.py` | NEW | 0 | ~90 | הרצת צעד `shelter_routine` מול `local-pc-bridge` בחתימת `HMAC` תחת אישור opt-in |
| `services/notification_service/services/macro_catalog.py` | MOD | 141 | ~158 | הוספת מאקרו `shelter` (השתקה, השהיית `focus_guard`, התראת desktop) תחת סיווג `MEDIUM` + `requires_hitl=True` |
| `services/notification_service/services/macro_runner.py` | MOD | 182 | ~194 | ניתוב צעד `shelter_routine` ל-`oref_shelter_macro.py` (בתוספת עדכון קטן ב-`shared/schemas_macro.py` ל-`MacroStepKind`, בבעלות Track 0 או C) |
| `services/notification_service/services/dispatcher.py` | MOD | 157 | ~174 | הוספת 3 טופיקי `oref.*` ל-`SUBSCRIBED_TOPICS` והאצלה ל-`oref_event_handler.py` |

*(הערה לתיאום: `shared/schemas_macro.py` (`69` LOC) יורחב ב-`Track 0` כך שיכלול את `"shelter_routine"` ב-`MacroStepKind` — כדי ש-Track C לא ייגע באף קובץ תחת `shared/`.)*

### Track D — `services/hitl_service/` & `services/mcp_server_service/`
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `services/hitl_service/config.py` | MOD | 28 | ~36 | הוספת `oref_alerts_service_url` ו-`oref_alerts_timeout_seconds` |
| `services/hitl_service/handlers_phase45_oref.py` | NEW | 0 | ~140 | Execution handlers ל-`oref_subscribe_city` ו-`oref_unsubscribe_city` (אימות RBAC, קריאה ל-`oref-alerts-service`, חתימת `AuditLedgerSigner` ו-dry-run preview) |
| `services/hitl_service/handlers.py` | MOD | 192 | ~198 | רישום `PHASE45_HANDLERS` ו-`build_phase45_dry_run_preview` (אם יעבור `198` LOC → פיצול `handlers_registry.py`) |
| `services/hitl_service/policies.yaml` | MOD | 348 | ~362 | מדיניות `oref_subscribe_city` ו-`oref_unsubscribe_city`: `risk_level: MEDIUM`, `ttl_seconds: 900`, `allow_auto_approve: false` |
| `services/hitl_service/Dockerfile` | MOD | 22 | ~24 | אימות שכל קבצי `hitl_service` ו-`shared` הדרושים מועתקים (כבר מעתיק `COPY shared ./shared` ו-`COPY services/hitl_service ./services/hitl_service`) |
| `services/mcp_server_service/tools_oref_clients.py` | NEW | 0 | ~125 | חילוץ `InMemoryOrefAlertsClient` ו-`HttpOrefAlertsClient` + הרחבת קריאת `stats` ו-`profiles` |
| `services/mcp_server_service/tools_oref_alerts.py` | SPLIT+MOD | 195 | ~155 | שמירת חוזה `#90` (`oref_alerts_ops`) ותמיכה לא-שוברת בפעולות קריאה נוספות (`stats`, `profiles`) |
| `services/mcp_server_service/tools_registry_phase44.py` | MOD | 64 | ~72 | עדכון `enum` ותיאור סכמה באופן תואם לאחור בלבד |

### Track E — `services/local_pc_bridge/` & `services/israel_lifeops_service/`
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `services/local_pc_bridge/focus_guard_router.py` | MOD | 162 | ~188 | הוספת `pause()` / `resume()` בטוחים על `FocusSessionManager` (לשימוש שגרת המקלט) |
| `services/local_pc_bridge/shelter_router.py` | NEW | 0 | ~130 | נתיב `/pc/shelter/activate` ו-`/pc/shelter/status` (מוגן `HMAC` + `dry_run` כברירת מחדל): השתקת מדיה, השהיית `focus_guard`, והתראת desktop (mock בטוח ב-non-Windows/tests) |
| `services/local_pc_bridge/main.py` | MOD | 192 | ~194 | חיבור `include_router(shelter_router)` בלבד |
| `services/israel_lifeops_service/config.py` | MOD | 58 | ~68 | הוספת `il_shelters_api_url` (`data.gov.il`), `il_shelters_live_enabled=False`, `il_shelters_allowed_hosts` |
| `services/israel_lifeops_service/shelters_il.py` | NEW | 0 | ~160 | שליפת מקלטים ציבוריים בקריאה בלבד מול `data.gov.il` עם SSRF allowlist + dataset fallback דטרמיניסטי וחישוב מרחק Haversine |
| `services/israel_lifeops_service/shelters_router.py` | NEW | 0 | ~75 | נתיב `GET /api/v1/lifeops/shelters` עם `safety_disclaimer` ו-`<untrusted_data source="data_gov_il">` |
| `services/israel_lifeops_service/main.py` | MOD | 194 | ~196 | חיבור `include_router(create_shelters_router(svc_cfg))` בלבד |

### Track F — `services/api_gateway/` & `web/control-plane/`
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `services/api_gateway/lifespan.py` | MOD | 99 | ~103 | הוספת `oref_alerts_service_url` ו-`oref_alerts_enabled` ל-`GatewaySettings` |
| `services/api_gateway/command_center_oref.py` | NEW | 0 | ~95 | איסוף snapshot מטא-דאטה (`poller_state`, `active_count`, קטגוריות, אירועים אחרונים) עם timeout קצר (`1.5s`) וללא קריסת SSE כשהשירות למטה |
| `services/api_gateway/command_center_sse.py` | MOD | 170 | ~182 | הוספת שדה `oref` ו-`active_alerts_count` אמיתי ל-`build_safe_snapshot()` ופליטת אירועי SSE `oref_status`, `oref_alert_triggered`, `oref_alert_cleared` |
| `web/control-plane/oref_panel.js` | NEW | 0 | ~135 | רינדור DOM בטוח (ללא `innerHTML`) של פאנל פיקוד העורף מתוך אירועי ה-`SSE` הקיימים |
| `web/control-plane/index.html` | MOD | 206 | ~224 | הוספת `<script src="oref_panel.js?v=phase45" defer>` ו-`<section>` ייעודי לפאנל Oref |
| `web/control-plane/styles.css` | MOD | 256 | ~285 | עיצוב צבעי איום ומצב `poller_state` בפאנל (ללא שינוי חוקים קיימים) |

### Track G — Infrastructure, Tests & Evals
| File | Action | Current LOC | Est. LOC | Responsibility |
| --- | --- | ---: | ---: | --- |
| `infra/postgres/init-dbs.sql` | MOD | 4 | ~5 | הוספת `CREATE DATABASE oref_db;` |
| `infra/prometheus/alert_rules.yml` | MOD | 263 | ~290 | התראות חדשות ל-debounce, כשל Kafka, כשל HA webhook ו-`degraded > 60s` |
| `infra/k8s/base/configmap.yaml` | MOD | — | +18 | משתני env לא-סודיים של Phase 45 (`OREF_DEBOUNCE_SECONDS`, `OREF_DEGRADED_ALERT_SECONDS`, `OREF_WEBHOOK_ENABLED="false"`, `IL_SHELTERS_LIVE_ENABLED="false"`, וכו') |
| `infra/k8s/base/services/oref-alerts-service.yaml` | MOD | 95 | ~108 | הזרקת `KAFKA_ENABLED`/`KAFKA_BOOTSTRAP_SERVERS` והפניה אופציונלית ל-`OREF_DATABASE_URL` דרך `secretKeyRef` (optional) |
| `docker-compose.yml` | MOD | 858 | ~882 | משתני Phase 45 תחת `oref-alerts-service`, `notification-service`, `hitl-service`, `israel-lifeops-service`, `api-gateway` |
| `services/notification_service/Dockerfile` | MOD | 81 | ~85 | וידוא הכללת `shared/oref_*.py` והמודולים החדשים ב-image (כבר עושה `COPY shared ./shared` ו-`COPY services/notification_service ./services/notification_service`) |
| `tests/test_oref_v2_poller_events.py` | NEW | 0 | ~190 | בדיקות `cat`/`migun`, `debounce`, `storage`/`storage_ro` (`SELECT`+`LIMIT`+`timeout`), `kafka_publisher`, `degraded_monitor` |
| `tests/test_oref_v2_telegram_ux.py` | NEW | 0 | ~190 | בדיקות פרופילים ושעות שקט, `editMessageText` countdown, `/oref stats` PNG, `/oref test <city>`, מפות RTL/fallback ו-`telegram_callbacks.py` |
| `tests/test_oref_v2_integrations.py` | NEW | 0 | ~195 | בדיקות `HITL v2` handlers, `shelter_router` + `focus_guard pause`, `/briefing`, `/macro shelter`, SSRF של HA ו-`data.gov.il` fallback, ו-SSE snapshot |
| `evals/oref_alerts_v2.py` | NEW | 0 | ~140 | הרצת evals דטרמיניסטיים (`--mode deterministic --strict`) לאימות `untrusted_data`, `safety_disclaimer`, SSRF ו-Read-Only DB Guard |

## Decisions

### 1. רינדור עברית RTL במפות ותרשימי `PNG` (עם Graceful Fallback)
- **בחירה:** `Pillow` בלבד (`pillow>=10.0.0`, כבר קיים ב-`requirements.txt` וב-`notification_service/requirements.txt`) עבור מפות ותרשימי `/oref stats`. לתוויות עבריות במפה — בדיקת זמינות `python-bidi` + נתיב פונט `TTF` (`OREF_MAP_FONT_PATH` או פונטי מערכת מוכרים). בהיעדר אחד מהם, fallback אוטומטי לתוויות `ASCII` מ-`CITY_COORDS` ופונט ברירת המחדל של Pillow (ללא ריבועי `tofu`).
- **חלופות שנפסלו:** הוספת `matplotlib` / `cairo` / `libraqm` כתלות חובה — מגדיל את ה-image במאות מגה-בייט ושובר בדיקות בסביבות Windows/CI נקיות.

### 2. Kafka-First עם Fallback מבוקר כאשר `KAFKA_ENABLED=false`
- **בחירה:** `oref-alerts-service` מפרסם אירועים דרך `shared/events.py::KafkaEventBus`. כאשר `KAFKA_ENABLED=false` או כשאין ברוקר זמין: האירועים נשמרים ב-`published_events` (לטובת בדיקות והתאמה למוסכמת הפרויקט), ורק אם `OREF_DIRECT_NOTIFY_FALLBACK=true` מופעלת נפילה ישירה אל `POST /api/v1/notifications/test` (עם סימון `delivery_mode: "fallback"` למניעת כפילות מול צרכן Kafka פעיל).
- **חלופות שנפסלו:** מחיקה מוחלטת של מסלול ה-HTTP — היתה שוברת סביבות פיתוח ללא Kafka ואת תאימות העבר; הפעלה מקבילה של שניהם — היתה גורמת להתראות כפולות.

### 3. תמיכה דואלית ב-`SQLite` / `PostgreSQL` + `Read-Only DB Guard`
- **בחירה:** `sqlalchemy>=2.0.36` + `psycopg[binary]>=3.2.3` (תואם `requirements.txt` השורשי ו-`docker-compose.yml`). ברירת מחדל: `sqlite:////app/data/oref_alerts.db` (נגזר מ-`OREF_STATE_DB_PATH` הקיים כש-`OREF_DATABASE_URL` ריק). יצירת טבלאות (`oref_alert_history`, `subscription_profiles`, `subscriptions`) נעשית ב-`DDL` idempotent באתחול; שאילתות היסטוריה ו-`/stats` עוברות דרך `storage_ro.py` שכופה `SELECT` בלבד (בדיקת AST/prefix חוסמת כתיבה ו-multi-statement, `403 OREF_DB_READONLY_VIOLATION`), `LIMIT` מקסימלי (`<= 500`) ו-`timeout` קשיח (`504 OREF_DB_TIMEOUT`).
- **חלופות שנפסלו:** הרצת `alembic` כפוי בתוך `oref-alerts-service` בשלב זה — מוסיף סיכון תפעולי מיותר ל-`SQLite` PVC קטן (`100Mi`). במידת הצורך למיגרציות PG עתידיות ניתן להוסיף `alembic` ללא שינוי סכמה.

### 4. הגנת SSRF ב-Home Assistant Webhook וב-`data.gov.il` (`opt-in`)
- **בחירה:**
  - `oref_ha_webhook.py`: כבוי כברירת מחדל (`OREF_WEBHOOK_ENABLED=false`). חובת `https://`, אימות hostname מול `OREF_WEBHOOK_ALLOWLIST` (ברירת מחדל ריקה = חסימת כל יעד, `403 OREF_WEBHOOK_DENIED`), ביטול `follow_redirects`, ופתרון DNS שחוסם `127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.169.254` ו-`::1`. הטוקן נטען אך ורק מ-`OREF_WEBHOOK_TOKEN` ואינו נכתב ללוגים. כשל שליחה נרשם כ-`OREF_WEBHOOK_FAILED` (`502`) ללא retry אינסופי.
  - `shelters_il.py`: גישה לקריאה בלבד ל-`https://data.gov.il/...` (allowlist קשיח) עם `timeout<=5s` ו-dataset fallback אופליין דטרמיניסטי (`source="offline_fallback"`).

### 5. תאימות לאחור ושער HITL v2
- שומרים ללא שינוי את כל התגובות הקיימות ב-`/api/v1/oref/{status,active,history,subscriptions}` וב-MCP `#90` (רק מוסיפים שדות אופציונליים עם ערכי ברירת מחדל).
- פעולות כתיבה `oref_subscribe_city` / `oref_unsubscribe_city` מבוצעות בפועל רק דרך `hitl-service` (`handlers_phase45_oref.py`) לאחר אישור אנושי (`allow_auto_approve: false`, `risk_level: MEDIUM`), תוך אימות `RBAC` (`operator`/`developer`/`admin`) וחתימת קבלת audit ב-`AuditLedgerSigner`.

## Security & Observability

**Security Controls:**
- עיטוף כל קלט חיצוני (`oref.org.il`, `data.gov.il`) ב-`<untrusted_data source="oref_alerts">` / `<untrusted_data source="data_gov_il">`.
- `safety_disclaimer` חובה בכל תגובה, התראת Telegram, מפה ותדריך `/briefing`.
- מיסוך טוקנים (`Telegram`, `HA`, `PC_BRIDGE_SECRET`) בלוגים ובשגיאות; שימוש ב-`html.escape` ב-Telegram ו-DOM text nodes ב-`oref_panel.js`.
- `Read-Only DB Guard` (`SELECT` + `LIMIT` + `timeout`) על כל שאילתות האנליטיקה.

**New Prometheus Metrics (`oref-alerts-service:8017/metrics`):**
- `oref_debounce_flushed_total{category}` — ספירת גלי התראה שאוחדו ונשלחו.
- `oref_debounce_merged_alerts_total` — התראות שאוחדו בתוך חלון `debounce`.
- `oref_kafka_publish_failures_total` ו-`oref_kafka_publish_total{topic,result}` — פרסומי Kafka (`ok`/`fallback`/`error`) וכשלים.
- `oref_degraded_duration_seconds` (gauge) — כמה שניות הדוגם נמצא ברציפות במצב `degraded`.
- `oref_degraded_alerts_emitted_total` — התראות `degraded > 60s` שנשלחו (לאחר `cooldown`).
- `oref_db_queries_total{backend,mode}` ו-`oref_db_guard_blocks_total` — ביצועי DB וחסימות guard.
- (ב-`notification-service` דרך `metrics_registry` הקיים): `oref_webhook_denied_total`, `oref_ha_webhook_total{result}`, `oref_countdown_updates_total{result}`.

**New Prometheus Alert Rules (`infra/prometheus/alert_rules.yml`):**
- `OrefPollerDegradedOver60s` (`oref_degraded_duration_seconds > 60`, `for: 15s`, `severity: critical`)
- `OrefKafkaPublishFailures` (`increase(oref_kafka_publish_failures_total[5m]) > 0`, `severity: warning`)
- `OrefHAWebhookFailures` (`increase(oref_ha_webhook_total{result="error"}[10m]) > 2`, `severity: warning`)

## Risks / Trade-offs

- `[Telegram editMessageText rate limit (429)]` → עדכון ספירה לאחור במרווח ברירת מחדל `15s` עם כיבוד `Retry-After` בתגובת `429`, עצירה מיידית ב-`all_clear` וטיפול `try/except` ללא הפסקת ההתראה הראשונית.
- `[התראות כפולות במעבר HTTP → Kafka]` → כיבוי `OREF_DIRECT_NOTIFY_FALLBACK` כאשר `KAFKA_ENABLED=true` והחיבור תקין; תאימות מזהה אירוע (`alert_id` + `wave_id`) ל-idempotency ב-`notification-service`.
- `[אי-זמינות פונט עברי ב-Docker image]` → fallback בטוח לאנגלית `ASCII` ב-`oref_map_render.py` ושמירה על בדיקות `PNG` ללא תלות בפונט מערכת.
- `[כשל ב-DNS/רשת אל data.gov.il או HA]` → timeout קשיח (`<= 5s`), ביטול redirects ו-offline fallback דטרמיניסטי ללא קריסת השירות.
- `[פיצול קבצים נושקים ל-200 LOC]` → פיצול מראש ב-Track A/B/D מונע חריגה ב-`check_line_limits.py` ומקטין סיכון קונפליקטים.
- `[תלות שרת-מול-שרת בשלב חיבור HITL]` → הגדרת `OREF_ALERTS_SERVICE_URL` ב-`hitl-service` עם timeout קשיח והחזרת `503` מסודר בלי לנעול את שאר תור ה-HITL.

## Migration Plan & Rollout

**Env Vars חדשים (ברירת מחדל בטוחה / opt-in):**
- `oref-alerts-service`: `OREF_DATABASE_URL=""`, `OREF_DEBOUNCE_SECONDS=7.0`, `OREF_DEGRADED_ALERT_SECONDS=60`, `OREF_DEGRADED_COOLDOWN_SECONDS=900`, `OREF_DIRECT_NOTIFY_FALLBACK=false`, `KAFKA_ENABLED=false` (ב-compose/k8s: `"true"`), `KAFKA_BOOTSTRAP_SERVERS=kafka:9092`.
- `notification-service`: `OREF_WEBHOOK_ENABLED=false`, `OREF_WEBHOOK_URL=""`, `OREF_WEBHOOK_ALLOWLIST=""`, `OREF_WEBHOOK_TOKEN=""` (env/secret בלבד), `OREF_SHELTER_MACRO_ENABLED=false`, `OREF_MAP_FONT_PATH=""`, `OREF_COUNTDOWN_EDIT_INTERVAL_SECONDS=15`.
- `hitl-service`: `OREF_ALERTS_SERVICE_URL=http://oref-alerts-service:8017`.
- `israel-lifeops-service`: `IL_SHELTERS_LIVE_ENABLED=false`, `IL_SHELTERS_API_URL=https://data.gov.il/api/3/action/datastore_search`.
- `api-gateway`: `OREF_ALERTS_ENABLED=true`, `OREF_ALERTS_SERVICE_URL=http://oref-alerts-service:8017`.

**Rollout Phases:**
1. פריסת `shared/` ו-`oref-alerts-service` עם `OREF_LIVE_ENABLED=false` ו-`OREF_DATABASE_URL=""` (שימוש ב-SQLite קיים + יצירת טבלאות חדשות בצורה idempotent).
2. אימות פרסום אירועי `oref.*` ב-`Kafka` והטמעה הדרגתית ב-`notification-service`, `audit-service`, `api-gateway`/`control-plane`, `hitl-service`, `israel-lifeops-service`, `local-pc-bridge`.
3. השארת `OREF_WEBHOOK_ENABLED`, `OREF_SHELTER_MACRO_ENABLED` ו-`IL_SHELTERS_LIVE_ENABLED` כבויים עד אישור ידני של בעל המערכת.
4. הרצת תרגיל `/oref test <city>` לאימות `E2E latency` ומסלולי התראה לפני הפעלה חיה.

**Rollback Strategy:**
- כיבוי feature flags (`OREF_WEBHOOK_ENABLED=false`, `OREF_SHELTER_MACRO_ENABLED=false`, `IL_SHELTERS_LIVE_ENABLED=false`) מיידי ללא build מחדש.
- במידת הצורך, החזרת `oref-alerts-service` למצב דליברי HTTP ישיר באמצעות `OREF_DIRECT_NOTIFY_FALLBACK=true` ו-`KAFKA_ENABLED=false`.
- טבלאות SQL החדשות (`oref_alert_history`, `subscription_profiles`) הן **תוספתיות בלבד** ואינן משנות את טבלת `subscriptions` הקיימת, ולכן rollback לגרסת Phase 44 אינו דורש שחזור DB.

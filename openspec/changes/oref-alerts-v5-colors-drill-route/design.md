# Design — Phase 49 (`oref-alerts-v5-colors-drill-route`)

## Architecture Overview

Phase 49 מוסיף 3 מודולים עצמאיים, קטנים ומבודדים (`<= 200 LOC` לכל קובץ) ללא שינוי ב-`app/`:

```text
[Oref Poller / Replay / Dry-Run Drill]
                  │
                  ▼
   shared/oref_state_machine.py          (Yellow / Red / Green FSM + Dedupe + Stale Guard)
      ├──► services/notification_service (Telegram /oref state | drill | route)
      ├──► PC Overlay / Home Assistant   (state_color + sound_profile)
      └──► Voice PWA                     (calm/concise Hebrew cue)

   shared/oref_drill_chaos.py            ◄── MCP #97 oref_drill_chaos_ops (Dry-Run + SLA)
   shared/oref_route_shield.py           ◄── MCP #98 oref_route_shield_ops (Forward heading + Dead zones)
```

## Module Breakdown (<= 200 LOC each)

1. **`shared/oref_state_machine.py`** (~130 LOC)
   - `AlertColor`: `Literal["idle", "yellow", "red", "green"]`
   - `SOUND_PROFILES`: `idle -> "none"`, `yellow -> "oref_early_yellow"`, `red -> "oref_siren_red"`, `green -> "oref_all_clear_green"`.
   - `SEVERITY_HEX`: `yellow -> "#F59E0B"`, `red -> "#EF4444"`, `green -> "#10B981"`, `idle -> "#64748B"`.
   - `apply_event(state, event)` -> בודק `event_id` ב-`seen_event_ids` (TTL ring buffer), אוכף אי-דריסת `red` ע"י אירוע ישן (`event_ts < active_ts`), ומצרף רשומה כרונולוגית ל-`feed`.

2. **`shared/oref_drill_chaos.py`** (~150 LOC)
   - `SCENARIOS`:
     - `standard_y_r_g`: מעבר מלא צהוב -> אדום -> ירוק.
     - `double_alert_dedupe`: שיגור כפול של `event_id` זהה לאימות `idempotency`.
     - `api_outage_fallback`: הדמיית `Timeout` בספק ראשי ואימות מעבר ל-fallback.
     - `stale_green_guard`: הזרקת `all_clear` ישן בזמן `red` פעיל.
   - מדידת זמנים עם `time.perf_counter()` לכל ערוץ סימולטיבי (`overlay_ms`, `telegram_ms`, `home_assistant_ms`, `voice_pwa_ms`) והחזרת `sla_passed`.
   - כל תגובה כוללת `is_drill: True`, `drill_banner: "DRILL / SIMULATION — תרגיל בלבד"`, ו-`executed_live_alert: False`.

3. **`shared/oref_route_shield.py`** (~160 LOC)
   - חישוב זווית bearing/delta בין `heading_deg` לוקטור `(vehicle -> shelter)` ב-Haversine טהור (אפס תלויות חיצוניות).
   - מקלט נחשב `"ahead"` כאשר `abs(angle_delta) <= 75°`.
   - `detect_dead_zones`: עובר על מקטעי `waypoints` ומסמן מקטע ללא מקלט במרחק `<= max_gap_m` (ברירת מחדל `1200m`).
   - `voice_driving_cue`: בונה משפט עברי קצר ותמציתי (`<= 12` מילים) ללא מילים מיותרות, מותאם להקראה קולית בזמן נהיגה.

4. **MCP Integration (`services/mcp_server_service/tools_oref_v5.py`)** (~140 LOC)
   - רושם את `#97` `oref_drill_chaos_ops` ו-`#98` `oref_route_shield_ops` ב-`TOOL_REGISTRY` (`96 -> 98`).
   - מחבר `propose_live_drill` למדיניות `HITL v2` (`action_type: "oref_live_drill"`, `risk_level: "HIGH"`, `allow_auto_approve: false`).

5. **Telegram & Agent Extension**
   - עדכון `OrefEmergencySuiteAgent` (`#52`) לחיבור `#97` ו-`#98`.
   - הוספת handlers עבור `/oref state`, `/oref drill [scenario]`, `/oref route` עם `html.escape()` לכל שדה טקסט והגבלת `chat.id`.

## Security & Reliability Controls

- **Zero False Alarms:** כל פלט של תרגיל מחייב `is_drill: true` ובאנר חזותי ברור.
- **No Unapproved Live Broadcasts:** `propose_live_drill` אינו מבצע שליחה אמיתית לעולם ללא אישור אנושי `HITL v2` (`HIGH`).
- **Offline First:** ללא חיבור רשת פעיל, `oref_route_shield_ops` מחזיר תוצאות cache דטרמיניסטיות עם `mode: "offline_cached"`.
- **XSS & PII Safe:** סינון `html.escape()` בכל כרטיס טלגרם, וללא שמירת מיקום מדויק לאורך זמן בלוגים.

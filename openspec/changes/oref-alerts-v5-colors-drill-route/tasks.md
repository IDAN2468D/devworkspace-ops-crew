# Tasks — Phase 49 (`oref-alerts-v5-colors-drill-route`)

## 1. Core Logic (`shared/`)
- [x] 1.1 ליצור `shared/oref_state_machine.py` (`<= 200 LOC`) עם מכונת מצבים `idle | yellow | red | green`, פרופילי צליל, פיד כרונולוגי, `idempotency` ו-stale-event guard.
- [x] 1.2 ליצור `shared/oref_drill_chaos.py` (`<= 200 LOC`) עם 4 תרחישי Dry-Run, מדידת `latency_ms` לערוצים, חישוב `SLA` ודגל חובה `is_drill: true`.
- [x] 1.3 ליצור `shared/oref_route_shield.py` (`<= 200 LOC`) עם סינון Haversine + `heading` למקלטים קדימה, זיהוי `dead_zone`, ו-`voice_driving_cue` (`<= 12` מילים) עם `offline_cached` fallback.

## 2. MCP Tools & HITL v2
- [x] 2.1 ליצור `services/mcp_server_service/tools_oref_v5.py` (`<= 200 LOC`) עבור `#97` `oref_drill_chaos_ops` ו-`#98` `oref_route_shield_ops`.
- [x] 2.2 לרשום את `#97` ו-`#98` ב-`TOOL_REGISTRY` (`96 -> 98`) ולהגדיר מדיניות `HITL v2` עבור `oref_live_drill` (`HIGH`, `allow_auto_approve: false`).
- [x] 2.3 לחבר את `#97` ו-`#98` לסוכן `#52` (`OrefEmergencySuiteAgent`).

## 3. Telegram & Notification Integration
- [x] 3.1 להוסיף את תתי-הפקודות `/oref state`, `/oref drill [scenario]` ו-`/oref route` עם כרטיסי HTML מוגני `XSS`, אימות `chat.id`, אימוג'י מצב (`🟡`/`🔴`/`🟢`) ובאנר `DRILL / SIMULATION`.

## 4. Tests & Evals
- [x] 4.1 ליצור `tests/test_phase49_oref_v5.py` המכסה: מעברי `Yellow -> Red -> Green`, חסימת `stale green`, הרצת 4 תרחישי Chaos, שער `HITL HIGH`, סינון `heading` קדימה, `dead_zone` אופליין ואורך `voice_cue_he <= 12`.
- [x] 4.2 לעדכן assertions קיימים של `TOOL_REGISTRY` (`96 -> 98`).
- [x] 4.3 ליצור `evals/oref_alerts_v5.py` ולחבר ל-`evals.runner --mode deterministic --strict`.

## 5. Verification Gate
- [x] 5.1 להריץ `cmd /c python scripts/check_line_limits.py` (וידוא `<= 200 LOC` בכל קובץ חדש/מעודכן).
- [x] 5.2 להריץ `cmd /c ruff check .` ו-`cmd /c pytest tests/ -q`.
- [x] 5.3 להריץ `cmd /c python -m evals.runner --mode deterministic --strict` (יעד: `1.0`).
- [x] 5.4 להריץ `cmd /c docker compose config -q` ולוודא `git diff --name-only app/` ריק.
- [x] 5.5 לפתוח ענף פיצ'ר נקי (`feat/phase49-oref-v5-colors-drill-route`), לבצע Conventional Commit ולפתוח PR לסקירת CodeRabbit.

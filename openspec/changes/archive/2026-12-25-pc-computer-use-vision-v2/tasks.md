# Tasks: Phase 37 — PC Computer-Use Vision V2 (`pc-computer-use-vision-v2`)

> **Human Gate:** יש לאשר את `proposal.md`, `spec.md`, `design.md` ו-`tasks.md` לפני התחלת מימוש קוד.

- [x] **1. הרחבת סכמות V2 ב-`shared/schemas_phase36_autopilot.py`**
  - הוספת `vision_click`, `right_click`, `drag`, `open_url` ל-`AUTOPILOT_ALLOWED_ACTIONS`.
  - הוספת `ctrl+l`, `ctrl+t`, `ctrl+w`, `ctrl+shift+p`, `f5` ל-`AUTOPILOT_SAFE_HOTKEYS` (ללא שינוי ב-`AUTOPILOT_DENIED_HOTKEYS`).
  - הוספת שדות מאומתים `end_x`, `end_y`, `url`, `target_description`, `max_retries_per_step` (`0..1`).
  - **אימות:** `uv run --with-requirements requirements.txt --with pytest pytest tests/test_phase36_pc_autopilot.py -q`

- [x] **2. יצירת `services/local_pc_bridge/vision_locator.py` (`<= 140 LOC`)**
  - מימוש `locate_ui_target(screenshot_b64, target_description, *, offline_mock=True)` המחזיר `(x, y, confidence)` עם סף `0.75` ושגיאת `VisionConfidenceError`.
  - תמיכה ב-Mock דטרמיניסטי לטסטים וב-Gemini Vision (`gemini-3.5-flash-lite`) במצב חי.
  - **אימות:** `uv run --with ruff ruff check services/local_pc_bridge/vision_locator.py`

- [x] **3. יצירת `services/local_pc_bridge/autopilot_actions_v2.py` (`<= 160 LOC`)**
  - מימוש `validate_safe_https_url(url)` (חסימת `file://`, SSRF פרטי ו-Hard Deny).
  - מימוש `emit_unicode_text(text)` (Clipboard + `Ctrl+V` עם שחזור ב-`finally`).
  - מימוש `emit_right_click`, `emit_drag` (תחומים ל-`GetWindowRect`), `emit_open_url` (`shell=False`), ו-`emit_vision_click`.
  - **אימות:** `uv run --with ruff ruff check services/local_pc_bridge/autopilot_actions_v2.py`

- [x] **4. חיבור לולאת `Observe → Act → Verify` ב-`autopilot_executors.py` ו-`autopilot_router.py`**
  - שילוב פעולות V2, הגבלת `max_retries_per_step <= 1`, תקציב זמן `<= 30s`, ובדיקת Hard Deny-List לפני ואחרי כל שלב.
  - מיפוי `VisionConfidenceError` ל-HTTP `422` ב-`autopilot_router.py`.
  - **אימות:** `uv run python scripts/check_line_limits.py`

- [x] **5. עדכון ה-Planner (`pc_autopilot_planner.py`) והכרטיס בטלגרם (`telegram_formatter.py`)**
  - זיהוי URL (`https://...`), קליק ימני, תיאורי Vision, קיצורי דפדפן/IDE ופקודות בעברית.
  - הצגת `vision_confidence` וסטטוס שלבי V2 בכרטיס ה-HTML של טלגרם.
  - **אימות:** `uv run --with ruff ruff check services/ops_agent_service/pc_autopilot_planner.py services/notification_service/services/telegram_formatter.py`

- [x] **6. טסטים מקיפים ואימות שערים מלא (`tests/test_phase37_pc_vision_v2.py`)**
  - כתיבת טסטים ל-`vision_click` (הצלחה + `422` בביטחון נמוך), הקלדת עברית + שחזור Clipboard, `right_click` + `drag`, `open_url` (תקין + חסימת SSRF/בנק), קיצורים חדשים, ולולאת `Observe → Act → Verify`.
  - **אימות סופי:**
    ```powershell
    openspec validate --all --strict
    uv run python scripts/check_line_limits.py
    git diff --name-only app/
    uv run --with ruff ruff check services/ shared/ tests/test_phase37_pc_vision_v2.py
    uv run --with-requirements requirements.txt --with pytest --with pytest-asyncio pytest tests/test_phase36_pc_autopilot.py tests/test_phase37_pc_vision_v2.py tests/test_notifications.py -q
    ```

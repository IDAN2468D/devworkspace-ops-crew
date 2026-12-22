# Tasks — `android-and-pc-app-launcher`

## 1. הרחבת קטלוג האפליקציות ל-Windows (`services/local_pc_bridge/`)
- [x] 1.1 צור את `services/local_pc_bridge/app_catalog.py` (`<= 150 LOC`) עם `DEFAULT_ALLOWED_APPS` המורחב (16 אפליקציות) ו-`resolve_app_executable`.
  - **אימות:** `cmd /c uvx ruff check services/local_pc_bridge/app_catalog.py`
- [x] 1.2 עדכן את `services/local_pc_bridge/config.py` לייבא מ-`app_catalog.py` ולשמור על תאימות לאחור מלאה.
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt pytest tests/test_phase18_*.py -v`

## 2. גשר אנדרואיד ופקודת `/phone` (`services/notification_service/`)
- [x] 2.1 צור את `services/notification_service/services/phone_bridge.py` (`<= 140 LOC`) עם `PhoneBridgeClient` (אכיפת `https://`, timeout `5s`), `InMemoryPhoneBridgeClient`, ומפת `DEFAULT_ANDROID_APPS` + Deep Links.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/services/phone_bridge.py`
- [x] 2.2 צור את `services/notification_service/services/phone_commands.py` (`<= 160 LOC`) המממש `/phone apps` ו-`/phone open <app>` עם `admin` RBAC, Allowlist ו-Deep-Link Fallback.
  - **אימות:** `cmd /c uvx ruff check services/notification_service/services/phone_commands.py`
- [x] 2.3 הוסף משתני `PHONE_BRIDGE_*` ל-`services/notification_service/config.py` ול-`.env.example`, וחווט `/phone` ב-`command_router.py` (תוך שמירה על `<= 200 LOC`).
  - **אימות:** `cmd /c python scripts/check_line_limits.py`

## 3. בדיקות ואימות מלא
- [x] 3.1 צור את `tests/test_android_and_pc_launcher.py` (`<= 190 LOC`) המכסה את כלל תרחישי ה-Spec (PC launch, PC reject, Android RBAC, Android webhook launch, Android reject, insecure URL reject, Deep-Link fallback).
  - **אימות:** `cmd /c uv run --with-requirements requirements.txt pytest tests/test_android_and_pc_launcher.py -v`
- [x] 3.2 הרץ את כלל שערי האימות של הפרויקט וודא `0` שגיאות ו-`0` עריכות ב-`app/`:
  - `openspec validate --all --strict`
  - `cmd /c uvx ruff check .`
  - `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`
  - `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`
  - `cmd /c python scripts/check_line_limits.py`
  - `cmd /c docker compose config -q`

## 4. סגירה וארכיון
- [x] 4.1 הרץ `/openspec-archive-change android-and-pc-app-launcher` ועדכן שורת סיכום ב-`docs/STATE.md`.

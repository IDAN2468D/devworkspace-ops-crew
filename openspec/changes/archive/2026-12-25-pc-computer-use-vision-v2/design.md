# Design: Phase 37 — PC Computer-Use Vision V2 (`pc-computer-use-vision-v2`)

## ארכיטקטורה וזרימת נתונים
```text
Telegram (/autopilot plan ...)
  │
  ▼
notification-service (autopilot_commands.py + telegram_formatter.py [HTML cards])
  │  POST /api/v1/hitl/enqueue (CRITICAL, allow_auto_approve=False, rollback_plan)
  ▼
hitl-service (handlers_phase36.py + AuditLedgerSigner JWS + HMAC-SHA256)
  │  POST /pc/autopilot/run-plan -> Local PC Bridge (127.0.0.1:8787)
  ▼
Local PC Bridge (Windows 11, loopback 127.0.0.1:8787, --with pyautogui)
  ├── autopilot_router.py        (HMAC + Kill Switch + structured 403/422/503 logs)
  ├── autopilot_executors.py     (Observe → Act → Verify loop, <= 8 steps, <= 30s)
  ├── autopilot_actions_v2.py    (NEW: vision_click, right_click, drag, open_url, Unicode paste)
  ├── vision_locator.py          (NEW: Gemini Vision coordinate resolver + offline CI mock)
  ├── gui_guard.py               (Hard Deny-List, EN/HE aliases, URL SSRF/Deny guard)
  └── gui_executors.py           (Win32 focus_window_win32 + bounded screen capture)
```

## מיפוי קבצים ומגבלת `<= 200 LOC`
כל מודול תחת `services/` ו-`shared/` נשמר מתחת ל-`200 LOC` (נאכף ע"י `scripts/check_line_limits.py`):

| קובץ | סטטוס | אחריות | תקרת LOC |
|---|---|---|---|
| `shared/schemas_phase36_autopilot.py` | עדכון | הוספת `vision_click`, `right_click`, `drag`, `open_url`, שדות `end_x`, `end_y`, `url`, `target_description`, והרחבת `AUTOPILOT_SAFE_HOTKEYS` | `<= 160` |
| `services/local_pc_bridge/vision_locator.py` | **חדש** | קריאת Gemini Vision לאיתור `(x, y, confidence)` מצילום מסך עטוף `<untrusted_data>` + Mock דטרמיניסטי ל-CI | `<= 140` |
| `services/local_pc_bridge/autopilot_actions_v2.py` | **חדש** | מימוש `vision_click`, `right_click`, `drag`, `open_url` (ולידציית SSRF + Hard Deny), והדבקת Unicode/עברית עם שחזור Clipboard | `<= 160` |
| `services/local_pc_bridge/autopilot_executors.py` | עדכון | שילוב `autopilot_actions_v2` ולולאת `Observe → Act → Verify` (`max_retries_per_step <= 1`, budget `<= 30s`) | `<= 195` |
| `services/local_pc_bridge/autopilot_router.py` | עדכון | מיפוי `VisionConfidenceError` ל-HTTP `422` + לוגים מפורשים | `<= 80` |
| `services/ops_agent_service/pc_autopilot_planner.py` | עדכון | זיהוי פקודות `open_url`, `vision_click`, `right_click`, קיצורי דפדפן/IDE וטקסט בעברית | `<= 195` |
| `services/notification_service/services/telegram_formatter.py` | קיים/עדכון | תצוגת סטטוס שלבי V2 (`vision_confidence`, `retried`, `open_url`) בכרטיס HTML | `<= 140` |
| `tests/test_phase37_pc_vision_v2.py` | **חדש** | טסטי unit + API offline מלאים לכל 4 השדרוגים וגבולות האבטחה | N/A |

## שכבות אבטחה (Zero-Trust Invariants)
- **URL Guard (`open_url`):** מאשר פרוטוקול HTTPS בלבד; חוסם HTTP לא מאובטח, גישה לקבצים מקומיים, `localhost`, טווחי IP פרטיים (`127.0.0.0/8`, `10.0.0.0/8`, `169.254.0.0/16`, `192.168.0.0/16`), וכל דומיין המכיל טוקן מ-`HARD_DENY_WINDOW_TOKENS`.
- **Vision Prompt-Injection Defense:** כל צילום מסך / טקסט מסך המועבר ל-Vision עובר `redact_screen_pii` ועיטוף `<untrusted_data source="pc_screen">`.
- **Clipboard Hygiene:** בהדבקת עברית/Unicode, שומרים את תוכן ה-Clipboard הקודם ומחזירים אותו בבלוק `finally` — לעולם לא משאירים סודות או טקסט זמני ב-Clipboard.
- **No Legacy Edits:** `git diff --name-only app/` חייב להישאר ריק.

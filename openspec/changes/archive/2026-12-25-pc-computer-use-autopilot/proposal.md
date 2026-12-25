# Proposal — `pc-computer-use-autopilot` (Phase 36)

## Why
שכבת ה-`Local PC Bridge` הנוכחית (Phases 18/22/22.5) תומכת בצילום מסך חי, פתיחת אפליקציות והרצת PowerShell Aliases, אך אינה מבצעת זרימות עבודה רב-שלביות על הדסקטופ (ראיית מסך → תכנון צעדים → קליק/הקלדה/גלילה/קיצור מקשים → אימות). שדרוג ה-Bridge ל-**Desktop Computer-Use Autopilot** מאפשר ביצוע משימות אמיתיות על Windows מטלגרם תוך שמירה על Zero-Trust מוחלט, Hard Deny-List בלתי-עקיף, אישור `HITL CRITICAL` ו-Kill Switch מיידי.

## What Changes
- הוספת `shared/schemas_phase36_autopilot.py`, נושאי Kafka `TOPIC_PC_AUTOPILOT_PLANNED = "pc.autopilot.planned"` ו-`TOPIC_PC_AUTOPILOT_EXECUTED = "pc.autopilot.executed"`, ורישום RBAC ל-`pc_computer_use_autopilot`.
- הרחבת `services/local_pc_bridge/` ב-`autopilot_executors.py` (מנוע ביצוע Windows `focus_window`, `click`, `type_text`, `hotkey` מאושר, `scroll`, `wait` עם `dry_run=True` ו-`PC_AUTOPILOT_LIVE_ENABLED=false` כברירת מחדל, בדיקת Hard Deny-List לפני **כל צעד**, חסימת קיצורים מסוכנים וצילום אימות) וב-`autopilot_router.py` (`POST /pc/autopilot/run-plan`).
- הוספת מתכנן `services/ops_agent_service/pc_autopilot_planner.py` וסוכן `#44` (`PCComputerUseAutopilotAgent`) ב-`agents_pc_autopilot.py` המתכנן עד `8` צעדים מתוך מסך מבודד `<untrusted_data source="pc_screen">` ללא ביצוע אוטומטי.
- הוספת כלי MCP `#83` (`pc_computer_use_autopilot`, `82 -> 83`) ב-`tools_pc_autopilot.py` + `tools_registry_phase36.py`.
- הוספת מדיניות ו-handler `pc_autopilot_execute_plan` (`CRITICAL`, `allow_auto_approve: false`, `ttl_seconds: 600`, חתימת `AuditLedgerSigner`) ב-`hitl_service`.
- הוספת פקודת טלגרם `/autopilot plan <מטרה> | status <plan_id> | abort` ב-`services/notification_service/services/autopilot_commands.py`.

## Impact & Guardrails
- תקרת `<= 200 LOC` לכל מודול Python, אפס עריכות ב-`app/`.
- Zero Auto-Execution: שום קליק או הקלדה חיים אינם מתבצעים ללא אישור `HITL CRITICAL` מפורש בטלגרם.
- עצירה מיידית באמצע תכנית אם ה-Kill Switch מופעל או שהחלון הפעיל עובר לחלון Hard-Deny (בנק, מנהל סיסמאות, UAC, Registry).

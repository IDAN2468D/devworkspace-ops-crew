# Design — `pc-live-vision-debugger`

## 1. ארכיטקטורה וזרימת נתונים
```text
Telegram / NL Prompt ("מה השגיאה על המסך שלי?")
  -> ops_agent_service (`ops_run_helpers.py` -> `agents_vision_debug.py`, bypass Semantic Cache)
  -> HITL Approval Gate (`hitl_service`) + Admin RBAC
  -> `local_pc_bridge` (`security_guard.py`: sensitive window check -> screenshot capture in memory)
  -> Gemini Vision Diagnosis -> returns `summary` + `root_cause` + `suggested_fix` (secret-redacted)
  -> Optional: handoff `suggested_fix` to `smart-clipboard-relay`
  -> Publish `TOPIC_PC_VISION_DIAGNOSED` (`pc.vision.diagnosed`, metadata only — NO screenshot bytes!)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_vision_debug.py` | `Create` | מודלי Pydantic v2 לבקשה ואבחון Vision | `<= 80` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_PC_VISION_DIAGNOSED` | `<= 150` |
| `shared/rbac_matrix.py` | `Modify` | רישום `pc_vision_debug` (Admin + HITL) | `<= 200` |
| `services/local_pc_bridge/security_guard.py` | `Modify` | הוספת `is_sensitive_window_title` | `<= 200` |
| `services/ops_agent_service/agents_vision_debug.py` | `Create` | תזמור HITL, ניתוח Vision וסינון סודות | `<= 160` |
| `services/ops_agent_service/routers/ops_run_helpers.py` | `Modify` | זיהוי פרומפט אבחון מסך בעברית/אנגלית | `<= 160` |
| `services/mcp_server_service/tools_vision_debug.py` | `Create` | כלי MCP #58 `pc_vision_debug` | `<= 110` |
| `services/mcp_server_service/tools_registry_phase25.py` | `Modify` | רישום `pc_vision_debug` | `<= 110` |
| `tests/test_pc_live_vision_debugger.py` | `Create` | בדיקות חלון רגיש, HITL, Vision mock ו-MCP | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **Privacy First:** חסימה אוטומטית של מנהלי סיסמאות, חלונות Incognito/InPrivate וקבצי `.env`.
- **Ephemeral Image Buffer:** צילום המסך מוחזק בזיכרון בלבד למשך קריאת האבחון ולא נשמר בדיסק או ב-Kafka.
- **Post-LLM Secret Redaction:** כל `suggested_fix` עובר סינון סודות לפני הצגה או העתקה ל-Clipboard.

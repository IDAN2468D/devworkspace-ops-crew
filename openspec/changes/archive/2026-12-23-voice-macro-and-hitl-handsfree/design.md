# Design — `voice-macro-and-hitl-handsfree`

## 1. ארכיטקטורה וזרימת נתונים
```text
Driver / LiveKit Voice Session (`services/voice_agent/worker.py`)
  -> `tools_handsfree.py`:
       1) Preview / Readback (`confirmed=False` -> Hebrew risk summary)
       2) Confirmed Dispatch (`confirmed=True` + RBAC + CRITICAL code check)
  -> `services/mcp_server_service/tools_voice_handsfree.py` (MCP #60 `voice_dispatch_macro`)
       ├─ Macro flow -> `macro_catalog` / `macro_runner`
       └─ HITL flow  -> `hitl_service` (`POST /hitl/actions/{id}/approve|reject`)
  -> Publish `TOPIC_VOICE_HANDSFREE_EXECUTED` (`voice.handsfree.executed`, metadata-only)
```

## 2. מיפוי קבצים ותקרת 200 שורות
| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_voice_handsfree.py` | `Create` | מודלי Pydantic v2 לשיגור מאקרו והכרעת HITL קולית | `<= 85` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_VOICE_HANDSFREE_EXECUTED = "voice.handsfree.executed"` | `<= 160` |
| `shared/rbac_matrix.py` | `Modify` | רישום `voice_dispatch_macro` תחת Phase 26 RBAC | `<= 195` |
| `services/voice_agent/tools_handsfree.py` | `Create` | כלי קול `dispatch_voice_macro` ו-`decide_voice_hitl` עם שער אישור | `<= 160` |
| `services/voice_agent/tools.py` | `Modify` | חיווט כלי ה-hands-free לרשימת הכלים של הסוכן | `<= 200` |
| `services/mcp_server_service/tools_voice_handsfree.py` | `Create` | כלי MCP #60 `voice_dispatch_macro` | `<= 100` |
| `services/mcp_server_service/tools_registry_phase26.py` | `Create` | רישום כלי MCP של Phase 26 (`#60–#64`) | `<= 110` |
| `services/mcp_server_service/tools_registry_phase25.py` | `Modify` | שרשור `tools_registry_phase26` | `<= 110` |
| `tests/test_voice_macro_hitl_handsfree.py` | `Create` | בדיקות אישור קולי, RBAC, `CRITICAL` code ו-MCP #60 | `<= 180` |

## 3. אבטחה (Zero-Trust)
- **Two-Step Verbal Confirmation:** אין ביצוע מיידי ללא `confirmed=True`; עבור `CRITICAL` נדרש `confirmation_code` תואם.
- **No Transcript PII in Kafka:** האירוע `voice.handsfree.executed` מכיל מטא-דאטה בלבד (`macro_name`, `action_id`, `decision`, `role`, `ok`) ללא תמליל קולי גולמי.
- **RBAC Matrix Enforcement:** תפקידים לא מורשים מקבלים `FORBIDDEN_ROLE` לפני כל קריאה ל-`hitl_service` או `macro_runner`.

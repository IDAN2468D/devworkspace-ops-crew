# Design — `proactive-morning-drive-briefing-v2`

## 1. ארכיטקטורה וזרימת נתונים

### זרימת טלגרם (`/briefing [morning | drive] [voice]`)
```text
Telegram `/briefing morning` או `/briefing drive voice`
  -> notification_service (`command_router.py` -> `briefing_v2_commands.py`)
  -> `briefing_v2_aggregator.py` (`asyncio.gather(..., return_exceptions=True)`, timeout `<= 5s` למקור):
       ├─ mode == "morning":
       │    ├─ Weather (Tomorrow.io / fallback לראשון לציון)
       │    ├─ Memory Reminders (`memory_consolidation_service` Read-Only)
       │    ├─ PC Health (`local_pc_bridge` `get_stats()` Read-Only)
       │    └─ Pending HITL Count (`hitl_service` Read-Only)
       └─ mode == "drive":
            ├─ Weather (תנאי דרך / גשם / עומס חום)
            ├─ Israel Transit (`israel_lifeops_service` Read-Only)
            ├─ Active IL Packages (`israel_lifeops_service` Read-Only)
            └─ Tip: הצעת `/macro run drive` (טקסט בלבד, ללא הפעלה)
  -> Sanitize external snippets (`<untrusted_data>` stripping)
  -> Build concise `voice_script_he` (`<= 120` words via `summarize_for_hebrew_voice`)
  -> Publish `TOPIC_BRIEFING_V2_GENERATED` (`briefing.v2.generated`) to Kafka
  -> Send Hebrew RTL summary to Telegram (+ optional `send_telegram_voice_reply`)
```

### זרימת MCP Read-Only (`generate_proactive_briefing`, כלי #52)
```text
OpsSupervisor / VoiceAgent / MCP Client (`viewer` / `developer` / `admin`)
  -> `mcp_server_service` (`tools_briefing_v2.py::generate_proactive_briefing`)
  -> `briefing_v2_aggregator.py` (Read-Only, offline fallback safe)
  -> Returns `ProactiveBriefingReport` JSON (`read_only: true`, zero side effects)
```

## 2. מיפוי קבצים ותקרת 200 שורות

| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `shared/schemas_briefing_v2.py` | `Create` | מודלי Pydantic v2: `BriefingMode`, `BriefingSection`, `ProactiveBriefingReport` | `<= 90` |
| `shared/events_topics.py` | `Modify` | הוספת `TOPIC_BRIEFING_V2_GENERATED = "briefing.v2.generated"` ל-`ALL_TOPICS` | `<= 125` |
| `shared/rbac_matrix.py` | `Modify` | הוספת `generate_proactive_briefing` ל-`_PHASE24_READ_ONLY_MCP_TOOLS` | `<= 170` |
| `services/notification_service/services/briefing_v2_aggregator.py` | `Create` | איסוף מקבילי Read-Only (`morning`/`drive`), `degraded_sources`, סניטציה ו-`voice_script_he` | `<= 180` |
| `services/notification_service/services/briefing_v2_commands.py` | `Create` | פקודת `/briefing [morning \| drive] [voice]`, עיצוב RTL בעברית, שליחת Voice ופרסום Kafka | `<= 160` |
| `services/notification_service/services/command_router.py` | `Modify` | חיווט `/briefing` ל-`briefing_v2_commands.handle_briefing_command` (שמירה על `<= 200 LOC`) | `<= 200` |
| `services/mcp_server_service/tools_briefing_v2.py` | `Create` | כלי MCP #52 `generate_proactive_briefing` (Read-Only, `viewer`/`developer`/`admin`) | `<= 90` |
| `services/mcp_server_service/tools_registry_phase24.py` | `Modify` | רישום `generate_proactive_briefing` (`51 -> 52` כלי MCP) | `<= 80` |
| `tests/test_briefing_v2.py` | `Create` | בדיקות יחידה לכל תרחישי ה-Spec (כולל `degraded_sources`, סניטציה, Voice, Kafka ו-MCP) | `<= 190` |

## 3. שיקולי אבטחה ובידוד
- **Strict Read-Only:** כל מקורות התדריך נקראים במצב קריאה בלבד. שום שלב לא משנה מצב במחשב, בטלפון, ביומן או ב-DB.
- **Prompt Injection Defense:** כל פלט חיצוני ממזג אוויר, תחבורה, חבילות או זיכרון מנוקה מתגיות `<untrusted_data>` ומקוצר לפני עיבוד או הפקה קולית.
- **Fault Isolation:** כל קריאת מקור עטופה ב-`asyncio.wait_for(..., timeout=5.0)` ו-`return_exceptions=True` — כישלון במקור אחד נרשם ב-`degraded_sources` ואינו מפיל את יתר הסעיפים.

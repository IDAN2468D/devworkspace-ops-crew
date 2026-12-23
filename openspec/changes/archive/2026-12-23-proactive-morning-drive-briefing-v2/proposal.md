# Proposal — `proactive-morning-drive-briefing-v2`

## Why
כיום המידע היומי של המשתמש מפוזר בין כמה פקודות ושירותים נפרדים (`/weather`, `/il transit`, `/il pkg`, `/memory`, `/pc status`, `/pending`), והתדריך הקולי ב-`voice_briefing.py` (Phase 9.4) אינו מאחד בזמן אמת את הנתונים מהשירותים החדשים שנוספו בשלבים 18–24 (`local_pc_bridge`, `memory_consolidation_service`, `israel_lifeops_service`, `/macro`).
מטרת השינוי היא לבנות מנוע **Proactive Morning & Drive Briefing 2.0** (`/briefing [morning | drive]`) שמספק:
1. תדריך מאוחד אחד בעברית RTL (ובאופציה קולית קצרה לרכב) לשני מצבי יום מרכזיים: **`morning`** (בוקר/עבודה) ו-**`drive`** (יציאה לנסיעה).
2. איסוף מקבילי **Read-Only בלבד** עם Timeout קשיח (`<= 5s` למקור) ו-Graceful Degradation (`degraded_sources`) כך שנפילת שירות אחד לעולם לא שוברת את התדריך.
3. חשיפת כלי MCP Read-Only #52 (`generate_proactive_briefing`) כך ש-`OpsSupervisor` ו-`voice_agent` יוכלו לשלוף את אותו תדריך מאוחד בלי Side Effects.

## What Changes
- **סכמות משותפות, Kafka ו-RBAC (`shared/`):**
  - יצירת `shared/schemas_briefing_v2.py` (`<= 90 LOC`) עם `BriefingMode`, `BriefingSection`, `ProactiveBriefingReport`.
  - הוספת `TOPIC_BRIEFING_V2_GENERATED = "briefing.v2.generated"` ל-`shared/events_topics.py`.
  - רישום `generate_proactive_briefing` ב-`_PHASE24_READ_ONLY_MCP_TOOLS` ב-`shared/rbac_matrix.py`.
- **אגרגטור תדריך 2.0 ופקודת טלגרם (`/briefing`) (`services/notification_service/services/`):**
  - יצירת `briefing_v2_aggregator.py` (`<= 180 LOC`) לאיסוף מקבילי Read-Only (`morning` / `drive`), סניטציית `<untrusted_data>`, ויצירת `voice_script_he` קצר דרך `summarize_for_hebrew_voice`.
  - יצירת `briefing_v2_commands.py` (`<= 160 LOC`) המממש `/briefing`, `/briefing morning`, `/briefing drive` (כולל אופציית `voice`), ושליחת אירוע `briefing.v2.generated`.
  - חיווט `/briefing` ב-`command_router.py` תוך שמירה קפדנית על `<= 200 LOC`.
- **כלי MCP Read-Only #52 (`services/mcp_server_service/`):**
  - יצירת `tools_briefing_v2.py` (`<= 90 LOC`) עם `generate_proactive_briefing` (`viewer`/`developer`/`admin`).
  - רישום ב-`tools_registry_phase24.py` (`51 -> 52` כלי MCP Gateway).

## Capabilities
### New Capabilities
- `proactive-morning-drive-briefing-v2`: אגרגטור תדריך בוקר ונסיעה מאוחד Read-Only (`/briefing [morning | drive] [voice]`) עם Graceful Degradation, סקריפט קולי לרכב, אירוע Kafka `briefing.v2.generated`, וכלי MCP Read-Only #52 (`generate_proactive_briefing`).

## Non-Goals / Out of Scope
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין הרצת פעולות כתיבה, שינוי יומן, פתיחת אפליקציות או הזמנות אוטומטיות מתוך `/briefing` (במצב `drive` מוצעת לכל היותר קריאה ל-`/macro run drive` כטקסט בלבד).
- אין הוספת שירות Docker/K8s חדש, מיגרציית DB או תלויות Python חדשות.
- אין הכנסת סודות או מפתחות API ל-Git.

## Impact
- **שירותים מושפעים:** `shared/`, `services/notification_service/`, `services/mcp_server_service/`.
- **בדיקות:** הוספת `tests/test_briefing_v2.py` (`<= 190 LOC`) ועדכון ספירת `TOOL_REGISTRY` (`51 -> 52`) בבדיקות הקיימות.

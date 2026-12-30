# Proposal: Phase 43 — Second Brain & Knowledge Graph (`second-brain-graph-ops`)

## למה השינוי נחוץ?
לאחר Phase 42 (`il-gov-bills-ops`), פלטפורמת `devworkspace-ops-crew` מריצה `88` כלי MCP ו-`49` סוכנים. למרות שקיימות יכולות RAG נקודתיות ומעקב משימות/חשבונות, עדיין חסר גרף ידע מקומי מאוחד ("Second Brain") שמקשר ישויות, החלטות, מקורות וקשרים סמנטיים לאורך זמן, מוצא מסלולים מוגבלי-עומק בין מושגים, מאתר סתירות לוגיות בין טענות, ומפיק תקציר תובנות שבועי דטרמיניסטי.

Phase 43 מוסיף את **MCP Tool `#89` (`second_brain_graph_ops`)**, **Agent `#50` (`SecondBrainGraphAgent`, דומיין `second_brain`)**, ופקודת טלגרם **`/brain`** — ב-**100% חינם ולוקאלי** (SQLite מקומי + Mock דטרמיניסטי ל-CI, ללא Neo4j ענני וללא מסדי גרף או APIs בתשלום).

## מה כולל השינוי?
1. **שכבת איסוף ומיגון קלט מקומית (`brain_ingest_guard.py`):**
   - אימות כתובות `https://` ציבוריות בלבד: חסימת `http://`, `file://`, `ftp://`, `javascript:`, `localhost`, `.local`, וכתובות IP פרטיות/Loopback/Link-Local/Metadata (כגון `127.0.0.1`, `10.x`, `172.16-31.x`, `192.168.x`, `169.254.169.254`, `::1`, `fc00::/7`, `fe80::/10`) עם HTTP `403` וקוד `BRAIN_SOURCE_DENIED`.
   - אכיפת גודל מקור מרבי `MAX_SOURCE_BYTES = 32768` bytes ב-UTF-8.
   - מיסוך סודות ו-PII (מפתחות API, טוקנים, AWS keys, ת"ז ישראלית `[REDACTED_IL_ID]`, כרטיסי אשראי, חשבונות בנק, מיילים וטלפונים).
   - נטרול ניסיונות Prompt Injection, בריחה של תגי סגירה `</untrusted_data>`, ועיטוף התוכן ב-`<untrusted_data source="brain_source">`.
2. **מאגר גרף ידע מקומי ב-SQLite (`brain_graph_store.py`):**
   - טבלאות `nodes` ו-`edges` ב-SQLite מקומי (ברירת מחדל `data/second_brain.sqlite3` או `SECOND_BRAIN_DB_PATH` / `:memory:`) עם בידוד קשיח לפי `tenant_id` בכל שאילתה, הכנסה, עדכון, מחיקה, חיפוש BFS, זיהוי סתירות, תקציר, מיזוג וגיזום.
   - חיפוש מסלול BFS תחום: `MAX_DEPTH = 3` (חריגה מחזירה `400 BRAIN_DEPTH_EXCEEDED`) ו-`MAX_NODES = 50`.
   - זיהוי סתירות דטרמיניסטי (`find_contradictions`) עבור קשרים סותרים (`supports`/`contradicts`, `likes`/`dislikes`, `enabled`/`disabled`, `is`/`is_not`) או מטא-דאטה מתנגשת לאותו צומת.
   - תקציר שבועי דטרמיניסטי (`weekly_digest`) המסכם מספרי צמתים/קשתות, צמתי מרכז (hubs), תוספות אחרונות וסתירות פתוחות.
   - פעולות כתיבה מבוקרות: `merge_nodes` ו-`prune_subgraph` (עם תמיכה ב-Mock/seed דטרמיניסטי ל-CI).
3. **שער HITL v2 ו-RBAC קפדני:**
   - פעולות קריאה (`query`, `path`, `contradictions`, `digest`) פתוחות ל-`viewer+` ורצות כ-Read-Only (`executed_write=False`).
   - `brain_ingest_source` (`MEDIUM`, `ttl_seconds=900`, `allow_auto_approve=False`, תפקיד `operator+`) — קליטת מקור מאומת וממוסך לגרף.
   - `brain_merge_nodes` (`HIGH`, `ttl_seconds=900`, `allow_auto_approve=False`, תפקיד `operator+`) — מיזוג צמתים כפולים.
   - `brain_prune_subgraph` (`CRITICAL`, `ttl_seconds=600`, `allow_auto_approve=False`, תפקיד `admin` בלבד, חתימת `AuditLedgerSigner` ו-`dry_run_preview` חובה) — גיזום תת-גרף.
4. **MCP `#89`, Agent `#50` ופקודת טלגרם `/brain`:**
   - רישום `second_brain_graph_ops` ב-`TOOL_REGISTRY` (`88 -> 89`) עם פרמטר `caller_role="viewer"`.
   - הוספת `SecondBrainGraphAgent` (`#50`) ב-`domain_router_phase35.py` תחת דומיין `second_brain`.
   - פקודת `/brain [query | path | ingest | contradictions | digest | merge | prune]` המציגה כרטיסי HTML מוגני XSS וכפתורי Inline.

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **אין שימוש ב-Neo4j ענני או במסדי גרף בתשלום** (ללא AuraDB, Neptune, או שירותי Embedding/LLM ענניים בתשלום) — 100% SQLite מקומי ו-Mock דטרמיניסטי ל-CI.
- אין ביצוע גישה חופשית לאינטרנט פנימי או פרוטוקולים לא מאובטחים — SSRF Guard חוסם כל מקור שאינו `https://` ציבורי בקוד `403 BRAIN_SOURCE_DENIED`.
- אין עקיפה של HITL v2 עבור פעולות כתיבה (`ingest`, `merge`, `prune`).
- אין שמירת סודות, טוקנים או מזהי PII גלויים בגרף — כל טקסט מקור עובר מיסוך ונעטף ב-`<untrusted_data source="brain_source">`.
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד בתקרת `<= 200 LOC` (`shared/schemas_phase43_second_brain.py` `<= 145 LOC`).

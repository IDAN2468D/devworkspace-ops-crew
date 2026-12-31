# Proposal: Phase 43 — Second Brain & Personal Knowledge Graph MCP (`second-brain-graph-ops`)

## למה השינוי נחוץ?
ל-`devworkspace-ops-crew` יש כבר חיפוש היברידי וקטורי (Elasticsearch + ChromaDB), אך חיפוש וקטורי מתקשה לענות על שאלות מרובות-קפיצות (multi-hop) כמו *"איך מאמר שקראתי על Agentic Security קשור לפרויקט X ולסרטון YouTube ששמרתי לפני חודש?"*.

Phase 43 מוסיף שכבת **Personal Knowledge Graph (Second Brain)** מקומית וחינמית (מבוססת SQLite Graph ללא צורך בשירות חיצוני בתשלום): **MCP Tool `#89` (`second_brain_graph_ops`)**, **Agent `#50` (`SecondBrainGraphAgent`, דומיין `second_brain`)**, ופקודת טלגרם **`/brain`** — לקליטת מקורות (מאמרים, תמלולי YouTube, הערות ופרויקטים), חילוץ ישויות וקשרים, שאילתות עומק (`graph_traverse`), זיהוי סתירות וחיבורים מפתיעים, וסיכום תובנות שבועי.

## מה כולל השינוי?
1. **מנוע גרף ידע מבודד `tenant_id` (`brain_graph_store.py`):** שמירת צמתים (`Node`: concept, project, person, source, insight) וקשתות (`Edge`: relates_to, contradicts, inspired_by, implements, depends_on) ב-SQLite/In-Memory עם חיפוש multi-hop תחום (`max_depth <= 3`, `max_nodes <= 50`).
2. **קליטת מקורות מאובטחת (`brain_ingest_guard.py`):**
   - קליטת טקסט, הערה או URL ציבורי (`https` בלבד) של מאמר/YouTube (`ingest_knowledge_source`) עם חסימת SSRF/Private-IPs (`403 BRAIN_SOURCE_DENIED`), תקרת גודל (`<= 32KB`), מיסוך סודות/PII ועיטוף `<untrusted_data source="brain_source">`.
   - חילוץ דטרמיניסטי של ישויות, תגיות וקשרים + מניעת כפילויות ו-Mock דטרמיניסטי ל-CI.
3. **שאילתות עומק, גילוי חיבורים ו-HITL v2 (`tools_second_brain.py` + `handlers_phase43.py`):**
   - Read-Only (`executed_write=False`): `query_graph`, `graph_traverse` (מסלול בין ישות A ל-B), `find_contradictions`, ו-`weekly_digest`.
   - State-Changing דרך `HITL v2`: `propose_ingest_source` (`MEDIUM`, `operator+`), `propose_merge_nodes` (`HIGH`, `operator+`) ו-`propose_prune_subgraph` (`CRITICAL`, `admin` בלבד, `allow_auto_approve=False`, `ttl_seconds=600`, `AuditLedgerSigner`).
4. **MCP `#89`, Agent `#50` ופקודת טלגרם `/brain`:**
   - פקודת `/brain [query <term> | path <A> -> <B> | digest | contradictions | ingest <url/note>]` עם כרטיסי HTML מוגני XSS וכפתורי Inline (`🧭 מסלול קשרים`, `🧠 סיכום שבועי`).
   - ניתוב טקסט חופשי מ-`domain_router.py` (`second_brain`) ל-`SecondBrainGraphAgent` (`#50`).

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- אין דרישה לתשתית Neo4j חיצונית או שירותי ענן בתשלום (100% SQLite מקומי/קונטיינר חינמי).
- אין גישה ל-URLs פרטיים/פנימיים (SSRF חסום קשיח) ואין שמירת סודות או PII בתוך צמתים בגרף.
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד בתקרת `<= 200 LOC`.

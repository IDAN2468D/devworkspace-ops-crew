# Proposal: Phase 41 — MCP Meta-Broker & Zero-Trust Federation Proxy (`mcp-meta-broker`)

## למה השינוי נחוץ?
לאחר Phase 40 (`crm-core-ops`), שרת ה-MCP של `devworkspace-ops-crew` מריץ כבר `86` כלי MCP מובנים ו-`47` סוכנים. עם זאת, בכל פעם שרוצים לחבר שירות חיצוני נוסף (כגון Notion, Linear, Figma, Context7, Stripe או Slack), נדרש פיתוח ייעודי חדש של סכמות, לקוח, טסטים ורישום.

Phase 41 מוסיף שכבת **MCP Federation / Meta-Broker** מאובטחת תחת ה-Zero-Trust וה-HITL v2 של הפלטפורמה: **MCP Tool `#87` (`mcp_meta_broker`)**, **Agent `#48` (`McpMetaBrokerAgent`, דומיין `mcp_broker`)**, ופקודת טלגרם **`/mcp`** — המאפשרים לחבר, לגלות ולהפעיל שרתי MCP חיצוניים (Streamable HTTP / JSON-RPC 2.0) בזמן ריצה, תחת בקרת אבטחה אחידה.

## מה כולל השינוי?
1. **Upstream Registry & Schema Pinning (`tools_mcp_broker.py`):** רישום שרתי MCP חיצוניים מבודדי `tenant_id` עם אימות `SHA-256` על סכמות הכלים (`tools/list`) לזיהוי ומניעת מתקפות **Rug-Pull / Schema Drift** (הסגר אוטומטי ב-`409 MCP_SCHEMA_DRIFT`).
2. **Zero-Trust Transport, SSRF & Tool-Poisoning Guard (`mcp_broker_guard.py` + `mcp_broker_client.py`):**
   - תמיכה ב-`https://` ציבורי בלבד עם חסימה קשיחה של `http://`, `stdio://`, `localhost`, כתובות RFC1918/Link-Local/Cloud Metadata (`403 MCP_UPSTREAM_DENIED`).
   - מניעת **Tool Shadowing** (חסימת כלי חיצוני שמנסה להתחזות לשם כלי מובנה ב-`TOOL_REGISTRY` ב-`403 MCP_TOOL_SHADOWING`).
   - ניקוי **Tool Poisoning** בתיאורי כלים ובתשובות, מיסוך סודות/טוקנים/PII, ועיטוף כל פלט ב-`<untrusted_data source="upstream_mcp:<server_id>">`.
   - תקרות קשיחות: timeout `<= 15s`, גודל תשובה `<= 32KB`, ומגבלת קצב (`rate limit`) פר-tenant + Mock דטרמיניסטי ל-CI.
   - הזרקת מפתחות גישה אך ורק באמצעות הפניית `vault_secret_ref` מ-`saas_vault_manage` (אפס סודות בטקסט גלוי).
3. **Read-Only Default & HITL v2 Gate (`handlers_phase41.py`):**
   - פעולות `list_servers`, `health`, `discover_tools` ו-`invoke_read` (לכלים המסווגים `read_only`) רצות ללא תופעות לוואי (`executed_write=False`).
   - פעולות משנות-מצב עוברות `HITL v2`: `propose_invoke_write` (`HIGH` / `CRITICAL`), `propose_register_server` (`CRITICAL`, `admin` בלבד, `allow_auto_approve=False`, `ttl_seconds=600`, חתימת `AuditLedgerSigner`) ו-`propose_remove_server` (`HIGH`, `admin` בלבד).
4. **MCP `#87`, Agent `#48` ופקודת טלגרם `/mcp`:**
   - פקודת `/mcp [list | health [server] | discover <server> | call <server> <tool> | register | remove]` עם כרטיסי HTML מוגני XSS וכפתורי Inline (`🔍 גלה כלים`, `🩺 בדיקת בריאות`).
   - ניתוב טקסט חופשי מ-`domain_router.py` (`mcp_broker`) ל-`McpMetaBrokerAgent` (`#48`).

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- **אין הרצה של שרתי MCP מקומיים ב-`stdio` / subprocesses בתוך פוד ה-K8s** (סיכון RCE; נתמך Streamable HTTP מעל `https://` ציבורי בלבד).
- אין שמירה של API keys או Bearer tokens בטקסט גלוי ברישום השרתים — רק `vault_secret_ref`.
- אין עקיפה של HITL עבור פעולות כתיבה חיצוניות (כל כלי שלא הוגדר במפורש כ-`read_only` מטופל כ-`write` כברירת מחדל — Fail-Closed).
- כל מודול Python חדש או ערוך תחת `services/`, `shared/` ו-`evals/` חייב לעמוד בתקרת `<= 200 LOC`.

# DevWorkspace Ops Crew — Microservices Architecture

מערכת `Multi-Agent` מבוזרת (`Microservices`) מבוססת `FastAPI`, `Agno`, `MCP`, `ChromaDB RAG`, `Apache Kafka` + `Kafka UI`, `Elasticsearch`, `PostgreSQL`, `Redis`, `Prometheus` ו-`Grafana` לאוטומציה יומיומית של `Gmail`, `Google Drive`, `Google Calendar` ו-`GitHub` עם שער אישורים אנושי (`HITL`).

## ארכיטקטורת השירותים

| שירות | פורט | תפקיד | אחסון / תשתית |
| :--- | :--- | :--- | :--- |
| `api-gateway` | `8000` | נקודת כניסה אחידה, אבטחת `JWT` + `HttpOnly Cookie`, הגבלת קצב (`Rate Limiting`), `X-Correlation-ID`, וניתוב לשירותים | `Redis` (עם `in-memory fallback`) |
| `auth-service` | `8001` | `Google OAuth 2.0` (`Gmail`, `Drive`, `Calendar`), הנפקת `JWT`, רענון טוקנים אוטומטי (`/google/refresh`) ושמירת טוקני `MCP` מבודדים לכל משתמש | `PostgreSQL` (`auth_db`) + `Kafka` |
| `hitl-service` | `8002` | תור אישורים אנושי (`HITL`) והרצת `Write Handlers` חיים (`Gmail API`, `Drive API`, `Calendar API`, `GitHub API`) רק לאחר אישור | `PostgreSQL` (`hitl_db`) + `Kafka` |
| `rag-service` | `8003` | אינדוקס וחיפוש סמנטי במסמכי `SPEC` | `ChromaDB` + `Kafka` |
| `ops-agent-service` | `8004` | צוות סוכני `Agno` + `Gemini` (`Gmail`, `Drive`, `Google Calendar`, `GitHub`) עם חיבורי `MCP` בקריאה בלבד (`Read-Only Allowlists`) | `HTTP` + `Kafka` |
| `search-service` | `8005` | צרכן `Kafka` בזמן אמת המאנדקס ל-`Elasticsearch`, חיפוש טקסט מלא, דוחות, ו**חיפוש היברידי (`RRF`)** המשלב `Elasticsearch` + `ChromaDB` | `Elasticsearch 8` + `Kafka` |
| `scheduler-service` | `8006` | מתזמן משימות אוטומטי (`morning_brief`, `drive_rag_sync`), ניהול משימות `CRUD` והפעלה ידנית | `Asyncio Scheduler` + `Kafka` |
| `kafka-ui` | `8080` | ממשק ניהול ויזואלי לצפייה ב-Topics, הודעות, `DLQ` ו-Consumer Groups | `Apache Kafka (KRaft)` |
| `elasticsearch` | `9200` | מנוע חיפוש טקסט מלא וסינון בזמן אמת (`ops-specs`, `ops-events`) | `Elasticsearch 8.15` |
| `redis` | `6379` | אחסון חלונות `Sliding Window Rate Limiting` עבור `api-gateway` | `Redis 7` |
| `prometheus` | `9090` | איסוף מדדי `/metrics` מכל `7` המיקרוסרוויסים | `Prometheus` |
| `grafana` | `3000` | דשבורדים וניטור מדדי מערכת וזמני תגובה | `Grafana` |

## אירועי Kafka (`Topics`) ו-`Dead Letter Queue`

- `auth.user.authenticated` — מפורסם ע"י `auth-service` בהתחברות/הרשמה.
- `hitl.action.requested` — מפורסם ע"י `hitl-service` בעת הפקדת פעולה לאישור (`gmail_draft`, `drive_move`, `calendar_event_create`, `github_issue`).
- `hitl.action.decided` — מפורסם ע"י `hitl-service` לאחר אישור/ביצוע/דחייה.
- `rag.document.ingested` — מפורסם ע"י `rag-service` ומאונדקס בזמן אמת ע"י `search-service` ל-`Elasticsearch`.
- `ops.run.completed` — מפורסם ע"י `ops-agent-service` בסיום הרצת `OpsSupervisor`.
- `scheduler.job.executed` — מפורסם ע"י `scheduler-service` בסיום הרצת משימה מתוזמנת.
- `ops.dlq` — תור `Dead Letter Queue` שאליו מנותבות הודעות לאחר מיצוי ניסיונות `Retry` אוטומטיים בצרכנים.

## נקודות קצה מרכזיות (`API Gateway` — פורט `8000`)

- **Swagger UI**: `http://127.0.0.1:8000/docs`
- **Aggregated Health**: `GET /health`
- **Prometheus Metrics**: `GET /metrics` (זמין בכל אחד מ-`7` המיקרוסרוויסים)
- **Google OAuth Login & Refresh**: `GET /api/v1/auth/google/login`, `POST /api/v1/auth/google/refresh`
- **Ops Crew Run**: `POST /api/v1/ops/run`
- **HITL Queue & Decisions**: `GET /api/v1/hitl/pending`, `POST /api/v1/hitl/{action_id}/decide`
- **Hybrid Search (`Elasticsearch` + `ChromaDB RRF`)**: `GET /api/v1/search/hybrid?q=...`
- **Full-Text Search & Reports**: `GET /api/v1/search/specs?q=...`, `GET /api/v1/search/events?q=...`, `GET /api/v1/search/reports/summary`
- **Scheduler Jobs**: `GET /api/v1/scheduler/jobs`, `POST /api/v1/scheduler/jobs`, `POST /api/v1/scheduler/jobs/{job_id}/trigger`

## הרצה מהירה עם Docker Compose

1. העתק את קובץ המשתנים והכנס את ה-`GOOGLE_API_KEY`:
   ```bash
   cp .env.example .env
   ```
2. הרם את כל המיקרוסרוויסים והתשתיות (`PostgreSQL`, `Kafka`, `Kafka UI`, `Elasticsearch`, `Redis`, `Prometheus`, `Grafana`):
   ```bash
   docker compose up -d --build
   ```
3. ממשקי ניטור וניהול זמינים:
   * **API Gateway Swagger**: `http://127.0.0.1:8000/docs`
   * **Aggregated Health**: `http://127.0.0.1:8000/health`
   * **Kafka UI**: `http://127.0.0.1:8080`
   * **Elasticsearch**: `http://127.0.0.1:9200`
   * **Prometheus**: `http://127.0.0.1:9090`
   * **Grafana**: `http://127.0.0.1:3000`

## הרצת טסטים (`pytest`)

הטסטים רצים בצורה מבודדת (ללא תלות בשרתי `Kafka` / `Elasticsearch` / `Redis` / `Gemini` חיצוניים):

```bash
uv run --with-requirements requirements.txt pytest -v
```

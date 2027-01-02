# Tasks

## 1. תצורה ומודול RSS מאובטח

- [x] 1.1 הוספת הגדרות `oref_news_auto_enabled`, `oref_news_poll_interval_seconds`, `oref_news_max_items`, `oref_news_feeds_json` ו-`oref_news_keywords` ב-`services/notification_service/config.py`, ואימות שהקובץ עובר `cmd /c uvx ruff check services/notification_service/config.py`.
- [x] 1.2 יצירת `services/notification_service/services/oref_news.py` (עד `200` שורות) הכולל משיכה אסינכרונית מ-`https://` בלבד (`<= 512 KB`, `timeout <= 6s`), הגנת Anti-XXE (`<!DOCTYPE`/`<!ENTITY`), פירוק RSS, סינון רלוונטיות/מילת חיפוש, הסרת כפילויות, פורמט HTML מוגן-XSS ו-`handle_oref_news_command` (כולל `news`, `news all`, `news <query>`, `news status`, `news on|off` עם RBAC `403`). אימות: `python scripts/check_line_limits.py` ו-`cmd /c uvx ruff check services/notification_service/services/oref_news.py`.

## 2. Poller רקע אופציונלי וחיווט פקודת `/oref`

- [x] 2.1 יצירת `services/notification_service/services/oref_news_poller.py` (עד `200` שורות) עם מטמון `deque(maxlen=300)`, סריקת Seed שקטה בהפעלה ראשונה, ושליחת עד `5` כותרות חדשות בלבד בכל מחזור (`>= 180s`). אימות: `cmd /c uvx ruff check services/notification_service/services/oref_news_poller.py`.
- [x] 2.2 חיווט `sub == "news"` וכפתור `📰 חדשות` (`oref_cmd:news`) ב-`services/notification_service/services/oref_commands.py` (תוך שמירה על `<= 200` שורות) והפעלת/כיבוי ה-poller ב-`services/notification_service/main.py` רק כש-`oref_news_auto_enabled=True`. אימות: `python scripts/check_line_limits.py` ו-`cmd /c uvx ruff check services/notification_service/`.

## 3. בדיקות יחידה ואינטגרציה

- [x] 3.1 יצירת `tests/test_oref_news.py` המכסה עם `httpx.MockTransport`: פירוק RSS תקין בעברית, דחיית `<!DOCTYPE`/`<!ENTITY` וכתובת `http://`, גבול גודל `512 KB`, סינון מילות מפתח ו-`all`, הסרת כפילויות, XSS escaping, חוזה JSON, אכיפת `403` ל-`viewer` ב-`/oref news on|off`, ו-Seed שקט ללא ספאם ב-poller. אימות: `cmd /c uv run --with-requirements requirements.txt pytest tests/test_oref_news.py tests/test_oref_video_alert.py -v`.
- [x] 3.2 הרצת שערי האימות המלאים: `cmd /c uvx ruff check .`, `cmd /c uv run --with-requirements requirements.txt pytest tests/ -v`, `cmd /c uv run --with-requirements requirements.txt python -m evals.runner --mode deterministic --strict`, `cmd /c docker compose config -q`, ו-`openspec validate oref-news-telegram`.

## 4. בנייה, פריסה ובדיקה חיה בטלגרם

- [x] 4.1 בניית image מעודכן `devworkspace-notification_service:local`, ייבוא ל-`desktop-control-plane` (`ctr -n k8s.io images import -`), rollout של `deployment/notification-service` ובדיקת שליחה חיה של `/oref news` לטלגרם (אימות קבלת כרטיס HTML חי תקין).

## Workflow follow-up

- העלאה בענף פיצ'ר `feat/oref-news-telegram` עם PR וביקורת `CodeRabbit` + `CI`.
- אחרי אישור ומיזוג, העברה לארכיון עם `openspec archive oref-news-telegram` ועדכון שורה ב-`docs/STATE.md`.

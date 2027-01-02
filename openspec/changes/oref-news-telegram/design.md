# Design

## Context

`notification-service` כבר מפעיל את כל תתי-הפקודות של `/oref` דרך `services/notification_service/services/oref_commands.py` (כיום `198` שורות — קרוב מאוד לתקרת `200` השורות). הפרויקט נמנע מהוספת תלויות `pip` מיותרות ומשתמש ב-`httpx` וב-`html.escape` לרינדור כרטיסי Telegram HTML מוגני-XSS. ראו `proposal.md` למוטיבציה ודרישות על.

## Goals / Non-Goals

**Goals:**
- אספקת פיד חדשות ומבזקים בעברית בתוך `/oref news` ללא תלויות חדשות ועם צריכת משאבים אפסית (ללא GPU / ללא LLM).
- שמירה על תקרת `200` שורות בכל קובץ חדש ומעודכן.
- הפרדה נקייה בין לוגיקת RSS/פקודה (`oref_news.py`) לבין תזמון הרקע (`oref_news_poller.py`).

**Non-Goals:**
- שינוי ב-`app/`, ב-`oref-alerts-service`, ב-`mcp-server-service` או בחוזי `api-gateway`.
- שמירה קבועה במסד נתונים (ב-v1 מטמון ה-seen מנוהל בזיכרון כ-`deque(maxlen=300)`).

## Decisions

1. **שימוש ב-`httpx` + `xml.etree.ElementTree` עם הגנת Anti-XXE מפורשת**
   - **הנמקה:** `httpx` כבר מותקן ב-`requirements.txt` של השירות. דחיית גופי XML המכילים `<!DOCTYPE` או `<!ENTITY` לפני `ET.fromstring` מונעת מתקפות Billion Laughs / XXE בלי להוסיף חבילת `feedparser` או `defusedxml`.
   - **חלופה שנבחנה:** הוספת `feedparser` — נדחתה כדי לא להגדיל images ולא לשנות `requirements.txt`.

2. **מקורות ברירת מחדל מאומתים ב-`HTTPS` בלבד**
   - Ynet מבזקים (`https://www.ynet.co.il/Integration/StoryRss1854.xml`)
   - Ynet חדשות ראשיות (`https://www.ynet.co.il/Integration/StoryRss2.xml`)
   - מעריב חדשות (`https://www.maariv.co.il/rss/rsschadashot`)
   - Google News IL — פיקוד העורף (`https://news.google.com/rss/search?q=%D7%A4%D7%99%D7%A7%D7%95%D7%93+%D7%94%D7%A2%D7%95%D7%A8%D7%A3&hl=he&gl=IL&ceid=IL:he`)
   - **הנמקה:** ארבעת הקישורים אומתו חיים עם `HTTP 200 OK` ותוכן `<rss>/<item>`. ניתנים להחלפה דרך `OREF_NEWS_FEEDS_JSON`.

3. **ברירת מחדל שמרנית ללא ספאם (`OREF_NEWS_AUTO_ENABLED=false`)**
   - **הנמקה:** המשתמש יוכל למשוך כותרות מיד דרך `/oref news`, וכשירצה עדכונים שוטפים יפעיל בפקודה `/oref news on` (לבעלי הרשאה) או דרך משתנה סביבה `OREF_NEWS_AUTO_ENABLED=true`.

4. **חיווט מינימלי ב-`oref_commands.py` לשמירה על `<= 200` שורות**
   - מאחר ש-`oref_commands.py` נמצא על `198` שורות, איחוד ייבואי `oref_v3_commands`/`oref_v4a_commands`/`oref_v4b_commands` ואיחוד שורת הניתוב של `sub == "news"` יפנה שורות וישמור על הקובץ מתחת ל-`200` שורות.

## File Map & Line-Limit Compliance

| קובץ | פעולה | צפי שורות |
| :--- | :--- | :--- |
| `services/notification_service/services/oref_news.py` | חדש — טעינה, Anti-XXE, סינון, dedup, פורמט HTML, `handle_oref_news_command` | ~175 (`<= 200`) |
| `services/notification_service/services/oref_news_poller.py` | חדש — state runtime, `deque(maxlen=300)`, לולאת דגימה + `on`/`off` | ~120 (`<= 200`) |
| `services/notification_service/config.py` | עריכה — הוספת 5 שדות `oref_news_*` | ~88 (`<= 200`) |
| `services/notification_service/services/oref_commands.py` | עריכה — כפתור `📰 חדשות` + ניתוב `sub == "news"` | ~195 (`<= 200`) |
| `services/notification_service/main.py` | עריכה — הפעלה/ביטול נקי של ה-poller ב-`lifespan` | ~105 (`<= 200`) |
| `tests/test_oref_news.py` | חדש — בדיקות יחידה מבוססות `httpx.MockTransport` | ~170 |

## Risks / Trade-offs

- **שינוי פורמט/כתובת RSS עתידי מצד גוף תקשורת** → טיפול נפרד בכל מקור כך שכשל במקור אחד לא חוסם את השאר, וספירת `sources_ok` / `sources_failed` מדווחת בשקיפות.
- **תוכן חדשותי בלתי-מהימן / סנסציוני** → תווית הבהרה קבועה בכל כרטיס שמדובר בכותרות מאתרי חדשות ולא בהתרעה רשמית של `פיקוד העורף`, פלוס עטיפת קישור מאובטחת והסרת HTML זדוני.
- **איפוס Pod מאפס את מטמון הכותרות שנראו** → הסריקה הראשונה לאחר עלייה מבצעת Seed שקט בלבד כדי לא לשלוח היסטוריה ישנה.
- **הפצת סביבה בפוד מקומי (`Kubernetes`)** → לאחר מיזוג/בניית image חדש, יש לעדכן את `notification-service` ב-`desktop-control-plane` ולאמת מול `/oref news`.

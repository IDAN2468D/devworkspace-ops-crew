# Proposal

## Why

המערכת כבר מציגה התראות `פיקוד העורף` בזמן אמת בטלגרם (`/oref`), אך אין לה ערוץ מובנה לקבלת כותרות חדשות ומבזקים שוטפים בעברית הקשורים לפיקוד העורף ולמצב הביטחוני. הוספת שכבת חדשות RSS מאומתת ו-Read-Only מאפשרת למשתמש להתעדכן גם במבזקים רלוונטיים ישירות בתוך אותו בוט `/oref` — בלחיצת כפתור או כעדכון אוטומטי מרוכז ללא ספאם.

## What Changes

- הוספת מודול חדשות RSS חדש `services/notification_service/services/oref_news.py` (עד `200` שורות) ללא תלויות חיצוניות חדשות (`httpx` + `xml.etree.ElementTree` עם הגנות Anti-XXE, הגבלת גודל, Allowlist של `https://` בלבד וסינון כפילויות).
- תמיכה בפקודות טלגרם חדשות תחת `/oref news`:
  - `/oref news` — חדשות `פיקוד העורף` והמצב הביטחוני (עד `6` כותרות מסוננות ומאוחדות).
  - `/oref news all` — כלל המבזקים העדכניים מהמקורות המוגדרים.
  - `/oref news <מילת חיפוש>` — סינון דינמי לפי מילת מפתח (למשל `/oref news איראן`).
  - `/oref news status` — הצגת מצב המבזקים האוטומטיים ומספר המקורות הפעילים.
  - `/oref news on` / `/oref news off` — הפעלה או כיבוי זמני של הדגמה האוטומטית בזיכרון השירות (דורש תפקיד `operator`, `developer` או `admin`; אחרת `403`).
- הוספת מנגנון רקע אופציונלי `services/notification_service/services/oref_news_poller.py` (עד `200` שורות) כבוי כברירת מחדל (`OREF_NEWS_AUTO_ENABLED=false`), שבזמן הפעלה דוגם כל `900` שניות (מינימום `180` שניות), טוען את המאגר בסריקה הראשונה ללא הצפה, ושולח עד `5` כותרות חדשות בלבד בכל מחזור.
- הוספת כפתור אינטראקטיבי `📰 חדשות` (`callback_data: "oref_cmd:news"`) למקלדת הקיימת של `/oref`.
- הוספת הגדרות תצורה ב-`services/notification_service/config.py` ובדיקות יחידה מבוססות `httpx.MockTransport` ב-`tests/test_oref_news.py`.

## Non-Goals / Out of Scope

- אין שינויים בתיקיית `app/` (המונולית המורשת).
- אין גירוד (`scraping`) של אתרים בתשלום או עקיפת חסימות.
- אין קריאת LLM לסיכום כותרות בגרסה זו (שומר על אפס עלות, אפס השהיה ונאמנות מוחלטת לניסוח המקור).
- אין הוספת חבילות `pip` חדשות ל-`requirements.txt`.
- אין שינוי בחוזי `oref-alerts-service`, `mcp-server-service` או `api-gateway`.

## Capabilities

### New Capabilities
- `oref-news-telegram`: משיכה מאובטחת של פידים ציבוריים (RSS) בעברית עבור פיקוד העורף והמצב הביטחוני, סינון לפי מילות מפתח וזיהוי כפילויות, תצוגת כרטיס HTML מוגן-XSS בטלגרם דרך `/oref news` ודגימה אוטומטית אופציונלית ללא הצפה.

### Modified Capabilities
<!-- אין שינוי בדרישות של קפביליטי קיימות; החיבור ל-oref_commands.py הוא ניתוב של תת-פקודה חדשה בלבד. -->

## Impact

- **קבצים חדשים:**
  - `services/notification_service/services/oref_news.py`
  - `services/notification_service/services/oref_news_poller.py`
  - `tests/test_oref_news.py`
- **קבצים מעודכנים:**
  - `services/notification_service/config.py`
  - `services/notification_service/services/oref_commands.py` (ניתוב `sub == "news"` וכפתור `📰 חדשות` תוך שמירה על תקרת `200` שורות)
  - `services/notification_service/main.py` (הפעלה וכיבוי נקי של ה-poller האופציונלי ב-`lifespan`)
- **תלויות:** ללא חבילות חדשות; מקורות RSS מאומתים שחוזרים עם `HTTP 200 OK`:
  - `https://www.ynet.co.il/Integration/StoryRss1854.xml`
  - `https://www.ynet.co.il/Integration/StoryRss2.xml`
  - `https://www.maariv.co.il/rss/rsschadashot`
  - `https://news.google.com/rss/search?q=%D7%A4%D7%99%D7%A7%D7%95%D7%93+%D7%94%D7%A2%D7%95%D7%A8%D7%A3&hl=he&gl=IL&ceid=IL:he`

# Design — `android-and-pc-app-launcher`

## 1. ארכיטקטורה וזרימת נתונים

### צד המחשב (Windows — Local PC Bridge)
```text
Telegram `/pc open <app>` -> notification_service (`pc_commands.py`)
  -> HITL / PCBridgeClient (HMAC-SHA256) -> 127.0.0.1:8787 (`local_pc_bridge`)
  -> `app_catalog.py` (resolve Windows path) -> `subprocess.Popen(..., shell=False)`
```

### צד הסמארטפון (Android — MacroDroid Auto-Launch)
```text
Telegram `/phone open <app>` -> notification_service (`phone_commands.py`)
  -> Admin RBAC + `PHONE_ALLOWED_APPS` Allowlist
  -> `PhoneBridgeClient` -> HTTPS POST/GET `https://trigger.macrodroid.com/<device_id>/launch_app?app=<key>` (Header: `X-Phone-Bridge-Token`)
  -> MacroDroid on Android -> `Launch Application` (אוטומטי מלא!)
  -> (Fallback אם Webhook לא מוגדר: כפתור `InlineKeyboard` עם `https://` Deep Link)
```

## 2. מבנה קבצים ותקרת 200 שורות

| קובץ | פעולה | אחריות יחידה | תקרת שורות |
|---|---|---|---|
| `services/local_pc_bridge/app_catalog.py` | `Create` | קטלוג האפליקציות המורחב ל-Windows (`DEFAULT_ALLOWED_APPS`) + `resolve_app_executable` (תומך ב-`LocalAppData`, `Program Files`, `WindowsApps`) | `<= 150` |
| `services/local_pc_bridge/config.py` | `Modify` | ייבוא `DEFAULT_ALLOWED_APPS` ו-`resolve_app_executable` מ-`app_catalog.py` (מקצר את `config.py` ל-`~115 LOC`) | `<= 130` |
| `services/notification_service/services/phone_bridge.py` | `Create` | לקוח `PhoneBridgeClient` (אכיפת `https://`, timeout `5s`, `X-Phone-Bridge-Token`) + `InMemoryPhoneBridgeClient` + מפת Deep Links | `<= 140` |
| `services/notification_service/services/phone_commands.py` | `Create` | פקודות `/phone apps` ו-`/phone open <app>` עם `admin` RBAC, Allowlist ו-Deep-Link Fallback | `<= 160` |
| `services/notification_service/services/command_router.py` | `Modify` | חיווט `/phone` ל-`handle_phone_command` (שמירה על `<= 200 LOC`) | `<= 200` |
| `.env.example` | `Modify` | הוספת `PHONE_BRIDGE_WEBHOOK_URL`, `PHONE_BRIDGE_TOKEN`, `PHONE_ALLOWED_APPS` (placeholders בלבד) | — |
| `tests/test_android_and_pc_launcher.py` | `Create` | בדיקות יחידה לכל תרחישי ה-Spec | `<= 190` |

## 3. רשימות אפליקציות ברירת מחדל (ניתנות להרחבה ב-`.env`)
- **Windows (`PC_ALLOWED_APPS`):** `vscode`, `chrome`, `antigravity`, `spotify`, `terminal`, `notepad`, `postman`, `docker`, `cursor`, `edge`, `explorer`, `calc`, `whatsapp`, `telegram`, `discord`, `teams`.
- **Android (`PHONE_ALLOWED_APPS`):** `waze`, `whatsapp`, `spotify`, `youtube`, `maps`, `gmail`, `calendar`, `camera`, `clock`.

## 4. הגדרת MacroDroid באנדרואיד (חד-פעמי, 2 דקות)
1. התקן **MacroDroid** מ-Google Play ואשר הרשאת "הצגה מעל אפליקציות אחרות" (`Display over other apps`).
2. צור Macro חדש בשם `DevWorkspace App Launcher`:
   - **Trigger:** `Connectivity` ← **`Webhook (Url)`** ← מזהה `launch_app` (MacroDroid נותן לך כתובת `https://trigger.macrodroid.com/<id>/launch_app`, אותה שמים ב-`.env` תחת `PHONE_BRIDGE_WEBHOOK_URL`).
   - **Actions:** `If {lv=app} == waze` → `Launch Application (Waze)` (וכן הלאה לכל אפליקציה מאושרת).
   - **Constraints (אבטחה):** אימות פרמטר `token` שווה ל-`PHONE_BRIDGE_TOKEN`.

# Proposal — `android-and-pc-app-launcher`

## למה (Why)
כרגע ניתן לפתוח מהטלגרם רק 6 אפליקציות בסיסיות על המחשב המקומי (`vscode`, `chrome`, `antigravity`, `spotify`, `terminal`, `notepad`), ואין שום דרך לפתוח אפליקציות אוטומטית על סמארטפון **Android** ישירות מתוך בוט הטלגרם. מטרת השינוי היא:
1. להרחיב משמעותית את פתיחת האפליקציות על המחשב (`local_pc_bridge`) כולל תמיכה באפליקציות נוספות וב-Allowlist גמיש.
2. להוסיף ערוץ מאובטח לפתיחה אוטומטית מלאה של אפליקציות על **Android** דרך **MacroDroid Webhook** (עם פקודת `/phone open <app>` בטלגרם ו-Deep-Link Fallback).

## מה משתנה (What Changes)
- **הרחבת PC App Launcher (`services/local_pc_bridge/`):**
  - פיצול קטלוג האפליקציות וזיהוי הנתיבים למודול ייעודי `app_catalog.py` (`<= 180 LOC`) כדי לשמור על תקרת 200 שורות ב-`config.py`.
  - הוספת אפליקציות Windows מבוקרות (`postman`, `docker`, `cursor`, `edge`, `explorer`, `calc`, `whatsapp`, `telegram`, `discord`, `teams`) + תמיכה בנתיבי `LocalAppData` / `Program Files` / `WindowsApps`.
- **Android Auto-Launcher (`services/notification_service/` + MacroDroid Webhook):**
  - הוספת מודול `phone_commands.py` (`<= 170 LOC`) עם פקודות טלגרם `/phone apps` ו-`/phone open <app>` המוגנות ב-RBAC (`admin`) וב-Allowlist קשיח (`PHONE_ALLOWED_APPS`).
  - שליחת קריאת `HTTPS` מאובטחת (עם טוקן סודי ב-Header / Query פרמטרי) אל **MacroDroid Webhook URL** (או `InMemoryPhoneBridgeClient` במצב Mock/טסטים), עם Fallback אוטומטי לכפתור Deep Link אם ה-Webhook לא מוגדר.
  - תיעוד הגדרה קצרה בצד האנדרואיד (MacroDroid) ב-`design.md`.

## יכולות (Capabilities)
### New Capabilities
- `android-and-pc-app-launcher`: פתיחה אוטומטית מאובטחת של אפליקציות מאושרות באנדרואיד דרך `/phone open <app>` (MacroDroid Webhook + Deep-Link Fallback) וקטלוג אפליקציות מורחב ב-`local_pc_bridge` (`/pc open <app>`).

## גבולות גזרה (Non-Goals / Out of Scope)
- **אין לגעת ב-`app/`** (המונולית המורשת קפואה לחלוטין).
- אין תמיכה באוטומציית רקע ל-iOS (iPhone); הפתיחה האוטומטית היא ל-Android בלבד (ב-iOS ישמש רק ה-Deep-Link Fallback בלחיצה).
- אין פתיחת פורטים או שרתים על הטלפון, ואין הרצת פקודות חופשיות (`shell=True` אסור).
- אין התקנת תלויות Python חדשות (שימוש ב-`httpx` וב-stdlib הקיימים בלבד).
- אין העלאת סודות או כתובות MacroDroid אמיתיות ל-Git (הגדרה ב-`.env` / `.env.example` placeholders בלבד).

## השפעה (Impact)
- **שירותים מושפעים:** `services/local_pc_bridge/`, `services/notification_service/`.
- **הגדרות:** הוספת משתני `PHONE_BRIDGE_*` ל-`.env.example` ו-`config.py`.
- **בדיקות:** הוספת `tests/test_android_and_pc_launcher.py` (מכסה PC catalog + Android webhook + RBAC + Allowlist + Fallback).

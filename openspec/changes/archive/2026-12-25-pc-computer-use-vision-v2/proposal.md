# Proposal: Phase 37 — PC Computer-Use Vision V2 (`pc-computer-use-vision-v2`)

## למה השינוי נחוץ?
Phase 36 (`pc-computer-use-autopilot`) הפעיל בהצלחה אוטומציית דסקטופ רב-שלבית מאובטחת (Telegram → `k3s` → HITL v2 `CRITICAL` → `Local PC Bridge :8787`), אך עדיין מוגבל ל-7 פעולות בסיסיות, קואורדינטות סטטיות, הקלדת ASCII בלבד, וללא זיהוי אלמנטים ויזואלי או שליטה ייעודית בדפדפן וב-IDE.

Phase 37 משדרג את מנוע ה-Desktop Autopilot ב-4 יכולות ליבה שהופכות אותו ל-Computer-Use Agent אמיתי — תוך שמירה מלאה על Zero-Trust, `Hard Deny-List`, `HITL CRITICAL`, `<= 200 LOC` למודול, ו-0 נגיעות במונוליט `app/`.

## 4 השדרוגים הכלולים בשינוי
1. **Vision-Guided Clicking (`vision_click`):** צילום מסך תחום (`<= 1280x720`, `<= 512KB`, ממוסך PII), איתור קואורדינטות `(x, y)` של אלמנט UI לפי תיאור חופשי (דרך Gemini Vision או Mock דטרמיניסטי ב-CI) עם סף ביטחון `confidence >= 0.75` ובדיקת גבולות החלון הפעיל.
2. **הקלדה בעברית מלאה + עכבר מתקדם (`right_click`, `drag`):**
   - תמיכה בהקלדת עברית/Unicode ב-`type_text` באמצעות הדבקה מאובטחת דרך Clipboard (`Ctrl+V` עם שחזור ה-Clipboard המקורי).
   - הוספת `right_click` ו-`drag` (`x, y -> end_x, end_y`) התחומים תמיד לגבולות החלון הפעיל (`GetWindowRect`).
3. **שליטה בטוחה בדפדפן וב-IDE (`open_url` + קיצורי מקלדת מורחבים):**
   - הוספת פעולת `open_url` הפותחת כתובות `https://` מאושרות בלבד (חוסמת `file://`, כתובות פרטיות/SSRF ודומיינים ב-Hard Deny-List).
   - הרחבת `AUTOPILOT_SAFE_HOTKEYS` ב-`ctrl+l`, `ctrl+t`, `ctrl+w`, `ctrl+shift+p`, `f5` (בלי לגעת ב-`AUTOPILOT_DENIED_HOTKEYS`).
4. **לולאת `Observe → Think → Act → Verify` תחומה + כרטיס HTML עשיר בטלגרם:**
   - אימות ויזואלי אחרי כל צעד עם מקסימום retry אחד לצעד (`max_retries_per_step <= 1`), תקרת `<= 8` צעדים ו-timeout קשיח `<= 30s`, והצגת כרטיס סיכום HTML מסודר בטלגרם (`telegram_formatter.py`).

## Non-Goals / Out of Scope
- **0 שינויים במונוליט `app/`** (`git diff --name-only app/` חייב להישאר ריק).
- אין עקיפה של `HITL CRITICAL` (`allow_auto_approve` נשאר `False` תמיד, TTL `600s`, חתימת `AuditLedgerSigner` חובה).
- אין שימוש ב-`shell=True`, אין פתיחת פורט מעבר ל-`127.0.0.1:8787`, ואין הוספת `pyautogui` ל-`requirements.txt` (נשאר Windows-only ב-`scripts/start_pc_bridge.ps1`).
- אין הקלטת וידאו רציפה ואין שמירת צילומי מסך לא-ממוסכים בדיסק.

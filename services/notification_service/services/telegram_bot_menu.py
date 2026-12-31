"""Telegram slash-command menu entries registered via `setMyCommands`."""

from __future__ import annotations

TELEGRAM_BOT_COMMANDS: tuple[dict[str, str], ...] = (
    {"command": "help", "description": "מדריך שימוש ופקודות הבוט"},
    {"command": "bills", "description": "חשבונות ישראליים, חריגות, חידושים וטיוטות ערעור"},
    {"command": "brain", "description": "המוח השני וגרף הידע המקומי"},
    {"command": "task", "description": "הרצת משימה מיידית בביצוע אוטומטי"},
    {"command": "schedule", "description": "יצירת משימה מתוזמנת (שעה / דקות / Cron)"},
    {"command": "jobs", "description": "רשימת כל המשימות המתוזמנות"},
    {"command": "trigger", "description": "הפעלה מיידית של משימה מתוזמנת לפי מזהה"},
    {"command": "deletejob", "description": "מחיקת משימה מתוזמנת לפי מזהה"},
    {"command": "pending", "description": "צפייה בפעולות ממתינות בתור HITL"},
    {"command": "call", "description": "🎙️ שיחה קולית ליצירת משימות"},
    {"command": "avatar", "description": "פתיחת אוואטר מדבר חי (Simli Mini App)"},
    {"command": "voice", "description": "הפעלה/כיבוי של מענה קולי אוטומטי בטלגרם"},
    {"command": "email", "description": "הפעלה/כיבוי של התראות מייל אוטומטיות על פעולות"},
    {"command": "clear", "description": "ניקוי זיכרון השיחה של הצ'אט"},
)


def get_telegram_bot_commands() -> list[dict[str, str]]:
    """Return a mutable copy of the Telegram bot menu command definitions."""
    return [dict(item) for item in TELEGRAM_BOT_COMMANDS]


__all__ = ["TELEGRAM_BOT_COMMANDS", "get_telegram_bot_commands"]

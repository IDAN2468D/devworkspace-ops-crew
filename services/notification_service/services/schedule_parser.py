"""Parser for Telegram /schedule command arguments."""

from __future__ import annotations

import re
from typing import Any

_CRON_TOKEN_RE = re.compile(r"^[\d\*,/\-]+$")
_DAILY_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})\s+(.+)$", re.DOTALL)
_INTERVAL_RE = re.compile(r"^(?:every\s+)?(\d+)\s*([mh]?)\s+(.+)$", re.IGNORECASE | re.DOTALL)


def parse_telegram_schedule_args(raw_args: str) -> dict[str, Any]:
    """Parse '/schedule <HH:MM | Nm | Nh | 5-field-cron> <prompt>' into scheduler parameters."""
    cleaned = raw_args.strip()
    if not cleaned:
        raise ValueError(
            "חסרים פרמטרים. דוגמאות:\n"
            "• /schedule 08:30 הכן לי בריף בוקר מהמיילים והיומן\n"
            "• /schedule 60m בדוק מיילים דחופים ותכין טיוטות\n"
            "• /schedule 0 9 * * 0-4 סקור PRs פתוחים ב-GitHub"
        )

    cron_parts = cleaned.split(None, 5)
    if len(cron_parts) == 6 and all(_CRON_TOKEN_RE.match(tok) for tok in cron_parts[:5]):
        prompt = cron_parts[5].strip()
        if prompt:
            return {
                "cron_expression": " ".join(cron_parts[:5]),
                "interval_minutes": 60,
                "prompt": prompt,
            }

    daily_match = _DAILY_TIME_RE.match(cleaned)
    if daily_match:
        hour, minute, prompt = int(daily_match.group(1)), int(daily_match.group(2)), daily_match.group(3).strip()
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("שעה לא תקינה — יש להזין בפורמט HH:MM (למשל 08:30).")
        if not prompt:
            raise ValueError("יש להזין תיאור משימה אחרי השעה.")
        return {
            "cron_expression": f"{minute} {hour} * * *",
            "interval_minutes": 1440,
            "prompt": prompt,
        }

    interval_match = _INTERVAL_RE.match(cleaned)
    if interval_match:
        amount = int(interval_match.group(1))
        unit = interval_match.group(2).lower()
        prompt = interval_match.group(3).strip()
        minutes = amount * 60 if unit == "h" else amount
        if minutes < 1:
            raise ValueError("מרווח הזמן חייב להיות דקה אחת לפחות.")
        if not prompt:
            raise ValueError("יש להזין תיאור משימה אחרי מרווח הזמן.")
        return {"cron_expression": None, "interval_minutes": minutes, "prompt": prompt}

    raise ValueError(
        "פורמט תזמון לא זוהה. דוגמאות לשימוש:\n"
        "• /schedule 08:30 הכן לי בריף בוקר מהמיילים והיומן\n"
        "• /schedule 60m בדוק מיילים דחופים ותכין טיוטות\n"
        "• /schedule 2h בדוק PRs חדשים ב-GitHub\n"
        "• /schedule 0 9 * * 0-4 הכן בריף בוקר לימי עבודה"
    )

"""Offline threat-specific Pikud HaOref defense playbook cards (Phase 47)."""

from __future__ import annotations

from typing import Any

from shared.schemas_phase45_oref import SAFETY_DISCLAIMER, ThreatCategory

OFFICIAL_OREF_PORTAL_URL = "https://www.oref.org.il"

PLAYBOOKS: dict[str, dict[str, Any]] = {
    "rockets": {
        "title_he": "ירי רקטות וטילים",
        "steps_he": [
            "היכנסו מיד לממ\"ד, ממ\"ק, מקלט או חדר מדרגות פנימי וסגרו דלת וחלון.",
            "הישארו במרחב המוגן 10 דקות לפחות או עד להודעה רשמית על סיום אירוע.",
            "התרחקו מחלונות ואל תעצרו לצלם — בשטח פתוח שכבו על הקרקע והגנו על הראש בידיים.",
        ],
    },
    "uav_aircraft": {
        "title_he": "חדירת כלי טיס עוין",
        "steps_he": [
            "היכנסו מיד למרחב מוגן בהתאם לזמן ההתגוננות וסגרו דלת וחלון.",
            "המתינו להנחיית סיום אירוע רשמית של פיקוד העורף לפני היציאה.",
            "אל תתקרבו לשברי יירוט או לכלי טיס שנפל — דווחו מיד למוקד 100.",
        ],
    },
    "earthquake": {
        "title_he": "רעידת אדמה",
        "steps_he": [
            "אם ניתן, צאו במהירות לשטח פתוח; אחרת היכנסו לממ\"ד והשאירו את הדלת פתוחה.",
            "במבנה ללא ממ\"ד עברו לחדר מדרגות או שבו מתחת לרהיט כבד הרחק מחלונות.",
            "אל תשתמשו במעלית והתרחקו מקווי חשמל ומבנים רעועים.",
        ],
    },
    "radiological": {
        "title_he": "אירוע רדיולוגי",
        "steps_he": [
            "היכנסו למבנה סגור (רצוי ממ\"ד), סגרו דלתות וחלונות וכבו מערכות מיזוג.",
            "הישארו בפנים והאזינו להנחיות השירותים הרשמיים.",
            "במקרה של חשיפה חיצונית הסירו בגדים חיצוניים, התקלחו והמתינו לעדכון.",
        ],
    },
    "hazardous_materials": {
        "title_he": "אירוע חומרים מסוכנים",
        "steps_he": [
            "היכנסו למבנה סגור, אטמו חלונות ודלתות וכבו מזגנים ומאווררים.",
            "הימנעו משהייה באזורים נמוכים והיצמדו להנחיות הרשויות בזמן אמת.",
            "צאו מהמבנה רק לאחר הודעה רשמית על חזרה לשגרה.",
        ],
    },
    "tsunami": {
        "title_he": "חשש לצונאמי",
        "steps_he": [
            "התרחקו מיד מקו החוף לפחות 1 ק\"מ או עלו לקומה רביעית ומעלה בבניין יציב.",
            "אל תגיעו לחוף לצפות בגלים ואל תחזרו עד הודעת ביטול רשמית.",
            "עקבו אחר הנחיות פיקוד העורף והרשות המקומית.",
        ],
    },
    "terrorist_infiltration": {
        "title_he": "חדירת מחבלים",
        "steps_he": [
            "היכנסו מיד למבנה, נעלו דלתות וחלונות וכבו אורות חיצוניים ופנימיים מיותרים.",
            "הימנעו משהייה בקרבת חלונות ודלתות, השתיקו טלפונים והיכנסו לחדר פנימי.",
            "צאו רק לאחר קבלת אישור רשמי וברור מכוחות הביטחון או מפיקוד העורף.",
        ],
    },
    "pre_alert": {
        "title_he": "התרעה מקדימה",
        "steps_he": [
            "הישארו דרוכים וקרובים למרחב מוגן זמין — זו אינה אזעקה סופית.",
            "בדקו שדרך הגישה למרחב המוגן פנויה ועקבו אחר עדכונים רשמיים.",
        ],
    },
    "pre_alert_update": {
        "title_he": "עדכון התרעה מקדימה",
        "steps_he": [
            "המשיכו לשהות סמוך למרחב מוגן ופעלו בהתאם לעדכון האחרון מפיקוד העורף.",
            "אל תצאו לשטחים פתוחים מרוחקים עד להודעת הרגעה רשמית.",
        ],
    },
    "all_clear": {
        "title_he": "סיום אירוע — חזרה לשגרה",
        "steps_he": [
            "האירוע הסתיים — ניתן לצאת מהמרחב המוגן אלא אם התקבלה הנחיה חדשה.",
            "אם נתקלתם בשברי יירוט או נפל, אל תגעו ודווחו למשטרת ישראל (מוקד 100).",
        ],
    },
    "unknown": {
        "title_he": "הנחיות כלליות — פיקוד העורף",
        "steps_he": [
            "היכנסו למרחב מוגן זמין ופעל לפי הנחיות ההתרעה הרשמית.",
            "התעדכנו מיד ביישומון פיקוד העורף או בפורטל החירום הלאומי.",
        ],
    },
}


def get_playbook(category: str | ThreatCategory | None = None) -> dict[str, Any]:
    """Return a single offline defense playbook card for the given threat category."""
    key = (str(category or "unknown")).strip().lower()
    if key not in PLAYBOOKS:
        key = "unknown"
    entry = PLAYBOOKS[key]
    return {
        "ok": True,
        "category": key,
        "title_he": entry["title_he"],
        "steps_he": list(entry["steps_he"]),
        "official_url": OFFICIAL_OREF_PORTAL_URL,
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


def list_playbooks() -> dict[str, Any]:
    """Return all offline defense playbook cards keyed by threat category."""
    items = {cat: get_playbook(cat) for cat in PLAYBOOKS}
    return {
        "ok": True,
        "count": len(items),
        "playbooks": items,
        "official_url": OFFICIAL_OREF_PORTAL_URL,
        "safety_disclaimer": SAFETY_DISCLAIMER,
    }


__all__ = ["OFFICIAL_OREF_PORTAL_URL", "PLAYBOOKS", "get_playbook", "list_playbooks"]

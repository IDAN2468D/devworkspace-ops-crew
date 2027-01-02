"""Time-to-shelter (migun_seconds) lookup table for Israel cities and alert zones."""

from __future__ import annotations

import re

UNKNOWN_MIGUN_LABEL_HE = "פעל לפי הנחיות פיקוד העורף"
_CLEAN_RE = re.compile(r"[\"'`״׳]+")

# Canonical shelter arrival times in seconds per city / zone (approximate HFC guidance).
MIGUN_SECONDS_BY_CITY: dict[str, int] = {
    # 0–15s: Gaza Envelope & Northern Border Line
    "מטולה": 15, "קריית שמונה": 15, "שלומי": 15, "כפר גלעדי": 15, "תל חי": 15,
    "מרגליות": 15, "מנרה": 15, "יראון": 15, "ברעם": 15, "סאסא": 15,
    "אביבים": 15, "זרעית": 15, "שתולה": 15, "ערב אל עראמשה": 15, "חניתה": 15,
    "ראש הנקרה": 15, "בצת": 15, "שדרות": 15, "בארי": 15, "כפר עזה": 15,
    "נחל עוז": 15, "ניר עוז": 15, "רעים": 15, "כיסופים": 15, "נירים": 15,
    "עין השלושה": 15, "כרם שלום": 15, "זיקים": 15, "נתיב העשרה": 15, "יד מרדכי": 15,
    "מפלסים": 15, "סעד": 15, "עלומים": 15, "ניר עם": 15, "גבים": 15, "איבים": 15,
    "אור הנר": 15, "עוטף עזה": 15, "מג'דל שמס": 15, "מסעדה": 15, "בניאס": 15,
    "שניר": 15, "קיבוץ דן": 15,
    # 30s: Western Galilee, Upper Galilee, Golan, Ashkelon, Western Negev
    "נהריה": 30, "מעלות תרשיחא": 30, "כברי": 30, "יחיעם": 30, "פקיעין": 30,
    "חורפיש": 30, "צפת": 30, "קצרין": 30, "חצור הגלילית": 30, "ראש פינה": 30,
    "יסוד המעלה": 30, "עכו": 30, "גליל עליון": 30, "גולן": 30, "אשקלון": 30,
    "נתיבות": 30, "אופקים": 30, "ברור חיל": 30,
    # 45s: Ashdod, Lachish, Lower Galilee, Carmiel
    "אשדוד": 45, "גן יבנה": 45, "קריית מלאכי": 45, "שפיר": 45, "לכיש": 45,
    "כרמיאל": 45, "בית ג'ן": 45, "מג'אר": 45, "דיר אל אסד": 45, "מג'ד אל כרום": 45,
    "סח'נין": 45, "עראבה": 45, "תמרה": 45, "קריית גת": 45, "גליל תחתון": 45,
    # 60s: Haifa, Krayot, Jezreel, Tiberias, Beer Sheva, Arad, Dimona, Rehovot/Yavne/Gedera
    "חיפה": 60, "קריית אתא": 60, "קריית ביאליק": 60, "קריית מוצקין": 60, "קריית ים": 60,
    "נשר": 60, "טירת כרמל": 60, "עתלית": 60, "שפרעם": 60, "טבריה": 60, "עין גב": 60,
    "מגדל": 60, "נצרת": 60, "נוף הגליל": 60, "עפולה": 60, "יקנעם": 60, "רכסים": 60,
    "קריית טבעון": 60, "רמת ישי": 60, "מגדל העמק": 60, "עמק יזרעאל": 60,
    "דאלית אל כרמל": 60, "עוספיא": 60, "באר שבע": 60, "עומר": 60, "להבים": 60,
    "מיתר": 60, "רהט": 60, "חורה": 60, "תל שבע": 60, "לקיה": 60, "שגב שלום": 60,
    "ערד": 60, "דימונה": 60, "ירוחם": 60, "ערערה בנגב": 60, "כסיפה": 60,
    "יבנה": 60, "גדרה": 60, "בני עי\"ש": 60, "קריית עקרון": 60, "מזכרת בתיה": 60,
    # 90s: Gush Dan, Sharon, Shfela, Hadera, Jerusalem, Center, Beit Shean, Dead Sea, Eilat
    "זכרון יעקב": 90, "חדרה": 90, "פרדס חנה": 90, "אור עקיבא": 90, "בנימינה": 90,
    "גבעת עדה": 90, "קיסריה": 90, "דור": 90, "אום אל פחם": 90, "כפר קרע": 90,
    "ערערה": 90, "בית שאן": 90, "כפר תבור": 90, "אילניה": 90, "עין חרוד": 90,
    "תל יוסף": 90, "נתניה": 90, "כפר יונה": 90, "אבן יהודה": 90, "קדימה צורן": 90,
    "תל מונד": 90, "טייבה": 90, "טירה": 90, "קלנסווה": 90, "כוכב יאיר": 90,
    "כפר סבא": 90, "רעננה": 90, "הוד השרון": 90, "הרצליה": 90, "רמת השרון": 90,
    "פתח תקווה": 90, "כפר קאסם": 90, "ראש העין": 90, "אלעד": 90, "בני ברק": 90,
    "רמת גן": 90, "גבעתיים": 90, "גבעת שמואל": 90, "קריית אונו": 90, "סביון": 90,
    "גני תקווה": 90, "תל אביב": 90, "חולון": 90, "בת ים": 90, "אזור": 90,
    "אור יהודה": 90, "יהוד": 90, "ראשון לציון": 90, "באר יעקב": 90, "נס ציונה": 90,
    "רחובות": 90, "לוד": 90, "רמלה": 90, "שוהם": 90, "מודיעין": 90, "אריאל": 90,
    "בית שמש": 90, "ירושלים": 90, "מעלה אדומים": 90, "מבשרת ציון": 90,
    "אבו גוש": 90, "צור הדסה": 90, "גבעת זאב": 90, "ביתר עילית": 90, "אפרת": 90,
    "השרון": 90, "השפלה": 90, "דן": 90, "ים המלח": 90, "עין גדי": 90, "מצדה": 90,
    "עין בוקק": 90, "מצפה רמון": 90, "שדה בוקר": 90, "מדרשת בן גוריון": 90,
    "חצבה": 90, "עין יהב": 90, "פארן": 90, "יהל": 90, "יטבתה": 90,
    "באר אורה": 90, "אילות": 90, "אילת": 90,
}


def format_migun_label_he(seconds: int | None) -> str:
    """Format shelter arrival time in Hebrew."""
    if seconds is None:
        return UNKNOWN_MIGUN_LABEL_HE
    if seconds <= 0:
        return "מיידי"
    if seconds == 60:
        return "דקה"
    if seconds == 90:
        return "דקה וחצי"
    return f"{seconds} שניות"


def resolve_migun_seconds(city: str) -> int | None:
    """Resolve shelter arrival seconds for a city/sub-zone, or None if unknown."""
    cleaned = _CLEAN_RE.sub("", (city or "").strip())
    if not cleaned:
        return None
    if cleaned in MIGUN_SECONDS_BY_CITY:
        return MIGUN_SECONDS_BY_CITY[cleaned]
    primary = re.split(r"\s*[-–—]\s*", cleaned, maxsplit=1)[0].strip()
    if primary in MIGUN_SECONDS_BY_CITY:
        return MIGUN_SECONDS_BY_CITY[primary]
    for key, secs in MIGUN_SECONDS_BY_CITY.items():
        if key in cleaned or primary in key:
            return secs
    return None


def resolve_strictest_migun(cities: list[str]) -> tuple[int | None, dict[str, int]]:
    """Return (min_migun_seconds_or_None, migun_by_city) across alert cities."""
    by_city: dict[str, int] = {}
    for city in cities:
        name = str(city or "").strip()
        if not name:
            continue
        secs = resolve_migun_seconds(name)
        if secs is not None:
            by_city[name] = secs
    strictest = min(by_city.values()) if by_city else None
    return strictest, by_city

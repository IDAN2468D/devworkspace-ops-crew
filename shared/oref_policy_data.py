"""Deterministic offline_fallback defense policy dataset and mock calendar for Phase 48A."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

DEFAULT_DISTRICT = "ראשון לציון"
_SNAPSHOT_TS = "2027-01-02T08:00:00+00:00"
_PREV_TS = "2027-01-01T08:00:00+00:00"

CURRENT_DEFENSE_POLICIES: dict[str, dict[str, Any]] = {
    "ראשון לציון": {
        "district": "ראשון לציון", "region_code": "shfela_rishon", "activity_level": "partial",
        "guidelines": {"education": "למידה מותנית במרחב מוגן תקני שניתן להגיע אליו בזמן ההתגוננות", "workplace": "פעילות מותרת במבנה או בקרבת מרחב מוגן תקני", "gatherings": "עד 30 איש בשטח פתוח ועד 100 איש במבנה", "gathering_limit": 30},
        "updated_at": _SNAPSHOT_TS, "source": "offline_fallback",
    },
    "תל אביב": {
        "district": "תל אביב", "region_code": "dan_tlv", "activity_level": "limited",
        "guidelines": {"education": "למידה מרחוק בלבד — אין לקיים פעילויות חינוכיות פרונטליות", "workplace": "עבודה רק במקום שבו קיים מרחב מוגן תקני נגיש", "gatherings": "הגבלת התקהלות חמורה: עד 10 איש בשטח פתוח ובתוך מבנה", "gathering_limit": 10},
        "updated_at": _SNAPSHOT_TS, "source": "offline_fallback",
    },
    "ירושלים": {
        "district": "ירושלים", "region_code": "jerusalem", "activity_level": "full",
        "guidelines": {"education": "ללא הגבלות — פעילות חינוכית מלאה כבשגרה", "workplace": "ללא הגבלות — פעילות מלאה", "gatherings": "ללא הגבלות התקהלות מיוחדות", "gathering_limit": 1000},
        "updated_at": _SNAPSHOT_TS, "source": "offline_fallback",
    },
    "חיפה": {
        "district": "חיפה", "region_code": "haifa_carmel", "activity_level": "partial",
        "guidelines": {"education": "פעילות חינוכית במבנים עם מרחב מוגן תקני בלבד", "workplace": "מותרת פעילות בקרבת מיגון תקני", "gatherings": "עד 30 איש בשטח פתוח ועד 150 במבנה", "gathering_limit": 30},
        "updated_at": _SNAPSHOT_TS, "source": "offline_fallback",
    },
    "באר שבע": {
        "district": "באר שבע", "region_code": "negev_beersheva", "activity_level": "full",
        "guidelines": {"education": "פעילות חינוכית מלאה תוך שמירת נגישות למרחב מוגן", "workplace": "ללא הגבלות מיוחדות", "gatherings": "עד 300 איש בשטח פתוח ובתוך מבנה", "gathering_limit": 300},
        "updated_at": _SNAPSHOT_TS, "source": "offline_fallback",
    },
    "צפון": {
        "district": "צפון", "region_code": "north_galilee", "activity_level": "essential",
        "guidelines": {"education": "אין לקיים פעילויות חינוכיות פרונטליות", "workplace": "משק חיוני בלבד — עבודה מרחוק מומלצת", "gatherings": "ללא התקהלויות — מקסימום 10 איש במקומות הכרחיים", "gathering_limit": 10},
        "updated_at": _SNAPSHOT_TS, "source": "offline_fallback",
    },
    "עוטף עזה": {
        "district": "עוטף עזה", "region_code": "gaza_envelope", "activity_level": "essential",
        "guidelines": {"education": "הנחיות מחמירות — למידה מרחוק בלבד", "workplace": "שירותים חיוניים בלבד עם מיגון צמוד (15 שניות)", "gatherings": "אסורה התקהלות בשטח פתוח; עד 10 איש במרחב מוגן", "gathering_limit": 10},
        "updated_at": _SNAPSHOT_TS, "source": "offline_fallback",
    },
}

PREVIOUS_DEFENSE_POLICIES: dict[str, dict[str, Any]] = {
    "ראשון לציון": {**deepcopy(CURRENT_DEFENSE_POLICIES["ראשון לציון"]), "activity_level": "full", "updated_at": _PREV_TS, "guidelines": {**CURRENT_DEFENSE_POLICIES["ראשון לציון"]["guidelines"], "gathering_limit": 300}},
    "תל אביב": {**deepcopy(CURRENT_DEFENSE_POLICIES["תל אביב"]), "activity_level": "partial", "updated_at": _PREV_TS, "guidelines": {**CURRENT_DEFENSE_POLICIES["תל אביב"]["guidelines"], "gathering_limit": 50}},
    "ירושלים": {**deepcopy(CURRENT_DEFENSE_POLICIES["ירושלים"]), "updated_at": _PREV_TS},
    "חיפה": {**deepcopy(CURRENT_DEFENSE_POLICIES["חיפה"]), "activity_level": "limited", "updated_at": _PREV_TS, "guidelines": {**CURRENT_DEFENSE_POLICIES["חיפה"]["guidelines"], "gathering_limit": 10}},
    "באר שבע": {**deepcopy(CURRENT_DEFENSE_POLICIES["באר שבע"]), "updated_at": _PREV_TS},
    "צפון": {**deepcopy(CURRENT_DEFENSE_POLICIES["צפון"]), "activity_level": "limited", "updated_at": _PREV_TS, "guidelines": {**CURRENT_DEFENSE_POLICIES["צפון"]["guidelines"], "gathering_limit": 30}},
    "עוטף עזה": {**deepcopy(CURRENT_DEFENSE_POLICIES["עוטף עזה"]), "updated_at": _PREV_TS},
}

_DISTRICT_ALIASES: dict[str, str] = {
    "tel aviv": "תל אביב", "תל אביב - יפו": "תל אביב", "גוש דן": "תל אביב", "דן": "תל אביב",
    "rishon lezion": "ראשון לציון", "ראשון": "ראשון לציון", "שפלה": "ראשון לציון",
    "jerusalem": "ירושלים", "haifa": "חיפה", "beer sheva": "באר שבע", "beersheba": "באר שבע",
    "north": "צפון", "גליל": "צפון", "גולן": "צפון", "gaza envelope": "עוטף עזה", "שדרות": "עוטף עזה",
}

MOCK_CALENDAR_MEETINGS: list[dict[str, Any]] = [
    {"meeting_id": "mtg_101", "title": "סנכרון מוצר וצוותי שטח", "district": "תל אביב", "start_time": "2027-01-03T10:00:00+02:00", "attendees": 25, "mode": "in_person", "organizer": "ops-lead"},
    {"meeting_id": "mtg_102", "title": "תדריך בטיחות רבעוני", "district": "ראשון לציון", "start_time": "2027-01-03T14:00:00+02:00", "attendees": 45, "mode": "in_person", "organizer": "safety-mgr"},
    {"meeting_id": "mtg_103", "title": "פגישת סטטוס יומית", "district": "חיפה", "start_time": "2027-01-03T09:30:00+02:00", "attendees": 12, "mode": "in_person", "organizer": "dev-lead"},
    {"meeting_id": "mtg_104", "title": "כנס לקוחות שנתי", "district": "צפון", "start_time": "2027-01-04T11:00:00+02:00", "attendees": 80, "mode": "in_person", "organizer": "biz-lead"},
    {"meeting_id": "mtg_105", "title": "סקירת ארכיטקטורה", "district": "ירושלים", "start_time": "2027-01-03T16:00:00+02:00", "attendees": 18, "mode": "hybrid", "organizer": "arch-lead"},
]


def normalize_district(district: str | None) -> str:
    """Resolve Hebrew/English aliases to a canonical district key in CURRENT_DEFENSE_POLICIES."""
    raw = (district or "").strip()
    if not raw:
        return DEFAULT_DISTRICT
    if raw in CURRENT_DEFENSE_POLICIES:
        return raw
    low = raw.lower()
    if low in _DISTRICT_ALIASES:
        return _DISTRICT_ALIASES[low]
    for key in CURRENT_DEFENSE_POLICIES:
        if key in raw or raw in key:
            return key
    for alias, target in _DISTRICT_ALIASES.items():
        if alias in low:
            return target
    return DEFAULT_DISTRICT


def get_district_policy(district: str | None) -> dict[str, Any]:
    """Return a deep copy of the current offline_fallback defense policy for the district."""
    return deepcopy(CURRENT_DEFENSE_POLICIES[normalize_district(district)])


def get_previous_district_policy(district: str | None) -> dict[str, Any]:
    """Return a deep copy of the previous offline_fallback snapshot for diff_policy."""
    return deepcopy(PREVIOUS_DEFENSE_POLICIES[normalize_district(district)])


def get_mock_meetings(district: str | None = None) -> list[dict[str, Any]]:
    """Return mock calendar meetings, optionally filtered by normalized district."""
    if not district or not district.strip():
        return deepcopy(MOCK_CALENDAR_MEETINGS)
    canonical = normalize_district(district)
    return deepcopy([m for m in MOCK_CALENDAR_MEETINGS if m["district"] == canonical])

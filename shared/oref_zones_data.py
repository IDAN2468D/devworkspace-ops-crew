"""Extended Israel alert zone coordinates (WGS84) complementing shared/oref_map_coords.py."""

from __future__ import annotations

import re

from shared.oref_map_coords import CITY_COORDS

_CLEAN_RE = re.compile(r"[\"'`״׳]+")

# Additional Pikud HaOref cities & sub-zones: key -> (lat, lng, ASCII display label)
EXTENDED_CITY_COORDS: dict[str, tuple[float, float, str]] = {
    # North, Upper Galilee & Golan
    "מג'דל שמס": (33.271, 35.771, "Majdal Shams"),
    "מסעדה": (33.231, 35.754, "Masade"),
    "בניאס": (33.248, 35.694, "Banias"),
    "שניר": (33.240, 35.676, "Snir"),
    "קיבוץ דן": (33.249, 35.653, "Kibbutz Dan"),
    "כפר גלעדי": (33.241, 35.575, "Kfar Giladi"),
    "תל חי": (33.233, 35.579, "Tel Hai"),
    "מרגליות": (33.214, 35.545, "Margaliot"),
    "מנרה": (33.195, 35.546, "Manara"),
    "יראון": (33.077, 35.456, "Yiron"),
    "ברעם": (33.043, 35.436, "Baram"),
    "סאסא": (33.028, 35.394, "Sasa"),
    "אביבים": (33.090, 35.454, "Avivim"),
    "זרעית": (33.103, 35.280, "Zarit"),
    "שתולה": (33.081, 35.318, "Shtula"),
    "ערב אל עראמשה": (33.097, 35.222, "Arab al-Aramshe"),
    "חניתה": (33.088, 35.174, "Hanita"),
    "ראש הנקרה": (33.086, 35.113, "Rosh HaNikra"),
    "בצת": (33.073, 35.125, "Betzet"),
    "כברי": (33.014, 35.149, "Kabri"),
    "יחיעם": (32.996, 35.222, "Yehiam"),
    "פקיעין": (32.976, 35.334, "Pekiin"),
    "חורפיש": (33.015, 35.349, "Hurfeish"),
    "בית ג'ן": (32.965, 35.382, "Beit Jann"),
    "חצור הגלילית": (32.982, 35.547, "Hatzor HaGlilit"),
    "ראש פינה": (32.969, 35.542, "Rosh Pinna"),
    "יסוד המעלה": (33.053, 35.605, "Yesud HaMaala"),
    "מג'אר": (32.890, 35.405, "Maghar"),
    "דיר אל אסד": (32.931, 35.264, "Deir al-Asad"),
    "מג'ד אל כרום": (32.921, 35.258, "Majd al-Krum"),
    "סח'נין": (32.864, 35.297, "Sakhnin"),
    "עראבה": (32.852, 35.338, "Arraba"),
    "תמרה": (32.853, 35.199, "Tamra"),
    "שפרעם": (32.805, 35.169, "Shfaram"),
    "קריית ים": (32.849, 35.069, "Kiryat Yam"),
    "עין גב": (32.785, 35.643, "Ein Gev"),
    "מגדל": (32.838, 35.502, "Migdal"),
    "כפר תבור": (32.687, 35.420, "Kfar Tavor"),
    "אילניה": (32.752, 35.409, "Ilaniya"),
    # Haifa, Carmel & Valleys
    "עתלית": (32.689, 34.940, "Atlit"),
    "דור": (32.617, 34.918, "Dor"),
    "בנימינה": (32.521, 34.946, "Binyamina"),
    "גבעת עדה": (32.517, 34.996, "Givat Ada"),
    "קיסריה": (32.500, 34.892, "Caesarea"),
    "אום אל פחם": (32.516, 35.152, "Umm al-Fahm"),
    "כפר קרע": (32.507, 35.052, "Kfar Qara"),
    "ערערה": (32.495, 35.095, "Arara"),
    "דאלית אל כרמל": (32.694, 35.048, "Daliyat al-Karmel"),
    "עוספיא": (32.720, 35.064, "Isfiya"),
    "רכסים": (32.750, 35.099, "Rekhasim"),
    "קריית טבעון": (32.722, 35.128, "Kiryat Tivon"),
    "רמת ישי": (32.704, 35.169, "Ramat Yishai"),
    "מגדל העמק": (32.677, 35.241, "Migdal HaEmek"),
    "עין חרוד": (32.560, 35.390, "Ein Harod"),
    "תל יוסף": (32.556, 35.398, "Tel Yosef"),
    # Sharon & Central Israel
    "כפר יונה": (32.317, 34.935, "Kfar Yona"),
    "אבן יהודה": (32.271, 34.888, "Even Yehuda"),
    "קדימה צורן": (32.278, 34.918, "Kadima-Zoran"),
    "תל מונד": (32.250, 34.918, "Tel Mond"),
    "טייבה": (32.266, 35.008, "Taibe"),
    "טירה": (32.234, 34.948, "Tira"),
    "קלנסווה": (32.285, 34.981, "Qalansawe"),
    "כוכב יאיר": (32.222, 34.970, "Kokhav Yair"),
    "כפר קאסם": (32.114, 34.977, "Kafr Qasim"),
    "אלעד": (32.052, 34.952, "Elad"),
    "גבעת שמואל": (32.078, 34.847, "Givat Shmuel"),
    "קריית אונו": (32.063, 34.856, "Kiryat Ono"),
    "סביון": (32.049, 34.878, "Savyon"),
    "גני תקווה": (32.061, 34.873, "Ganei Tikva"),
    "אזור": (32.024, 34.805, "Azor"),
    "שוהם": (31.999, 34.947, "Shoham"),
    "באר יעקב": (31.943, 34.835, "Beer Yaakov"),
    "מזכרת בתיה": (31.855, 34.843, "Mazkeret Batya"),
    "קריית עקרון": (31.860, 34.822, "Kiryat Ekron"),
    "בני עי\"ש": (31.782, 34.749, "Bnei Ayish"),
    "מבשרת ציון": (31.801, 35.150, "Mevaseret Zion"),
    "אבו גוש": (31.806, 35.109, "Abu Ghosh"),
    "צור הדסה": (31.719, 35.095, "Tzur Hadassah"),
    "גבעת זאב": (31.861, 35.166, "Givat Zeev"),
    "ביתר עילית": (31.698, 35.115, "Beitar Illit"),
    "אפרת": (31.656, 35.149, "Efrat"),
    # Gaza Envelope & Lachish
    "בארי": (31.425, 34.491, "Beeri"),
    "כפר עזה": (31.483, 34.534, "Kfar Aza"),
    "נחל עוז": (31.472, 34.497, "Nahal Oz"),
    "ניר עוז": (31.310, 34.402, "Nir Oz"),
    "רעים": (31.384, 34.460, "Reim"),
    "כיסופים": (31.374, 34.398, "Kissufim"),
    "נירים": (31.335, 34.396, "Nirim"),
    "עין השלושה": (31.351, 34.403, "Ein HaShlosha"),
    "כרם שלום": (31.228, 34.285, "Kerem Shalom"),
    "זיקים": (31.608, 34.521, "Zikim"),
    "נתיב העשרה": (31.571, 34.539, "Netiv HaAsara"),
    "יד מרדכי": (31.588, 34.557, "Yad Mordechai"),
    "מפלסים": (31.503, 34.558, "Mefalsim"),
    "סעד": (31.470, 34.535, "Saad"),
    "עלומים": (31.448, 34.513, "Alumim"),
    "ניר עם": (31.516, 34.581, "Nir Am"),
    "גבים": (31.509, 34.597, "Gevim"),
    "איבים": (31.524, 34.614, "Ibim"),
    "אור הנר": (31.552, 34.602, "Or HaNer"),
    "ברור חיל": (31.554, 34.649, "Bror Hayil"),
    "שפיר": (31.698, 34.725, "Shafir"),
    "לכיש": (31.564, 34.844, "Lakhish"),
    # South, Negev & Arava
    "עומר": (31.264, 34.848, "Omer"),
    "להבים": (31.373, 34.817, "Lehavim"),
    "מיתר": (31.326, 34.938, "Meitar"),
    "חורה": (31.298, 34.936, "Hura"),
    "כסיפה": (31.246, 35.091, "Kuseife"),
    "תל שבע": (31.247, 34.855, "Tel Sheva"),
    "לקיה": (31.329, 34.861, "Lakiya"),
    "שגב שלום": (31.198, 34.835, "Segev Shalom"),
    "ערערה בנגב": (31.158, 35.025, "Arara BaNegev"),
    "מדרשת בן גוריון": (30.852, 34.783, "Midreshet Ben-Gurion"),
    "שדה בוקר": (30.876, 34.792, "Sde Boker"),
    "עין גדי": (31.454, 35.388, "Ein Gedi"),
    "מצדה": (31.315, 35.353, "Masada"),
    "עין בוקק": (31.201, 35.362, "Ein Bokek"),
    "חצבה": (30.768, 35.276, "Hatzeva"),
    "עין יהב": (30.659, 35.236, "Ein Yahav"),
    "פארן": (30.365, 35.158, "Paran"),
    "יהל": (30.085, 35.126, "Yahel"),
    "יטבתה": (29.895, 35.059, "Yotvata"),
    "אילות": (29.578, 34.962, "Eilot"),
    "באר אורה": (29.711, 34.985, "Beer Ora"),
}

ALL_ZONE_COORDS: dict[str, tuple[float, float, str]] = {**CITY_COORDS, **EXTENDED_CITY_COORDS}

# Regional label lookup (ASCII/Hebrew region tag)
REGION_LABELS: dict[str, str] = {
    "עוטף עזה": "gaza_envelope",
    "גליל עליון": "upper_galilee",
    "גליל תחתון": "lower_galilee",
    "גולן": "golan",
    "עמק יזרעאל": "jezreel_valley",
    "השרון": "sharon",
    "השפלה": "shfela",
    "דן": "gush_dan",
    "ים המלח": "dead_sea",
}


def resolve_zone_coords(name: str) -> tuple[float, float, str] | None:
    """Resolve any Israel city or alert sub-zone label to (lat, lng, ascii_label)."""
    cleaned = _CLEAN_RE.sub("", (name or "").strip())
    if not cleaned:
        return None
    if cleaned in ALL_ZONE_COORDS:
        return ALL_ZONE_COORDS[cleaned]
    primary = re.split(r"\s*[-–—]\s*", cleaned, maxsplit=1)[0].strip()
    if primary in ALL_ZONE_COORDS:
        return ALL_ZONE_COORDS[primary]
    for key, coords in ALL_ZONE_COORDS.items():
        if key in cleaned or primary in key:
            return coords
    return None

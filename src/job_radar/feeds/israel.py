# ruff: noqa: RUF001  # Hebrew letters and quote marks are intended here
"""Decide whether a raw location text is in Israel (yes or no only; nothing is dropped)."""

import re
from functools import cache

ISRAELI_PLACES: frozenset[str] = frozenset(
    {
        # country
        "israel",
        "ישראל",
        "il",
        # Tel Aviv area
        "tel aviv",
        "tel-aviv",
        "tel aviv-yafo",
        "tel aviv yafo",
        "tel aviv-jaffa",
        "תל אביב",
        "תל-אביב",
        "תל אביב-יפו",
        "herzliya",
        "herzelia",
        "הרצליה",
        "ramat gan",
        "ramat-gan",
        "רמת גן",
        "givatayim",
        "גבעתיים",
        "bnei brak",
        "bnei-brak",
        "בני ברק",
        "holon",
        "חולון",
        "bat yam",
        "בת ים",
        "rishon lezion",
        "rishon le-zion",
        "rishon letsiyon",
        "ראשון לציון",
        "or yehuda",
        "אור יהודה",
        "petah tikva",
        "petach tikva",
        "petah tikvah",
        "petach tikvah",
        "פתח תקווה",
        "rosh haayin",
        "rosh ha'ayin",
        "ראש העין",
        "hod hasharon",
        "hod ha'sharon",
        "הוד השרון",
        "kfar saba",
        "kfar sava",
        "כפר סבא",
        "ra'anana",
        "raanana",
        "רעננה",
        "netanya",
        "נתניה",
        "airport city",
        "איירפורט סיטי",
        # centre and south
        "rehovot",
        "רחובות",
        "modi'in",
        "modiin",
        "modi'in-maccabim-re'ut",
        "מודיעין",
        "be'er sheva",
        "beer sheva",
        "beersheba",
        "beer-sheva",
        "באר שבע",
        # north
        "haifa",
        "חיפה",
        "yokneam",
        "yokneam illit",
        "יקנעם",
        "יקנעם עילית",
        "caesarea",
        "קיסריה",
        # Jerusalem
        "jerusalem",
        "ירושלים",
    }
)

# First split: commas, slashes, semicolons, pipes and the word "or".
_PART_SPLIT = re.compile(r"\s*(?:[,/;|]|\bor\b)\s*", re.IGNORECASE)
# Second split, only when a whole part is not a known place: hyphens ("Tel Aviv - Israel").
_HYPHEN_SPLIT = re.compile(r"\s*-\s*")
_SPACES = re.compile(r"\s+")


@cache
def _normalise(text: str) -> str:
    cleaned = text.replace("’", "'").replace("׳", "'").strip(" .\t\n")
    return _SPACES.sub(" ", cleaned).casefold()


def is_in_israel(location: str) -> bool:
    """True if any part of the location text names Israel or an Israeli place."""
    if not location:
        return False
    for part in _PART_SPLIT.split(location):
        name = _normalise(part)
        if not name:
            continue
        if name in ISRAELI_PLACES:
            return True
        if any(_normalise(piece) in ISRAELI_PLACES for piece in _HYPHEN_SPLIT.split(part)):
            return True
    return False

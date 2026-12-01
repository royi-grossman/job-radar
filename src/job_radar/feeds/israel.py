# ruff: noqa: RUF001  # Hebrew letters and quote marks are intended here
"""Decide whether a raw location text is in Israel (yes or no only; nothing is dropped).

"IL" alone is not a place ("Chicago, IL" is Illinois). Place names come from the country names,
the official list of Israeli localities (Hebrew names are sure, English names are weak) and
hand-kept English aliases. A US state, state code, "USA" or "United States" in the same
location vetoes English-script names there (revision 2).
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files

COUNTRY_NAMES: frozenset[str] = frozenset({"israel", "ישראל", "state of israel", "מדינת ישראל"})

# Common English spellings that the official list writes differently (already normalised).
ALIASES: frozenset[str] = frozenset(
    {
        "tel aviv",
        "tel-aviv",
        "tel aviv-yafo",
        "tel aviv yafo",
        "tel aviv-jaffa",
        "tel aviv jaffa",
        "herzliya",
        "herzelia",
        "petah tikva",
        "petach tikva",
        "petah tikvah",
        "petach tikvah",
        "be'er sheva",
        "beer sheva",
        "beer-sheva",
        "beersheba",
        "ra'anana",
        "raanana",
        "kfar saba",
        "kfar sava",
        "rishon lezion",
        "rishon le-zion",
        "rishon le zion",
        "rosh haayin",
        "rosh ha'ayin",
        "modi'in",
        "modiin",
        "hod hasharon",
        "hod ha'sharon",
        "yokneam",
        "yokneam illit",
        "airport city",
        "or yehuda",
        "bnei brak",
        "givatayim",
        "ramat gan",
        # more English spellings that differ from the official transliteration
        "caesarea",
        "eilat",
        "ashkelon",
        "nahariya",
        "nes ziona",
        "migdal haemek",
        "kiryat shmona",
        "kiryat ata",
        "kiryat malachi",
        "kiryat tivon",
        "safed",
        # revision 2: the cities where tech jobs are, in common spellings
        "jerusalem",
        "haifa",
        "ashdod",
        "netanya",
        "rehovot",
        "rehovoth",
        "ness ziona",
        "sderot",
        "zichron yaakov",
        "zikhron yaakov",
        "zikhron ya'akov",
        "zichron ya'akov",
        "rosh pina",
        "rosh pinna",
        "mevaseret zion",
        "tzfat",
        "jaffa",
        "yafo",
        "hertzliya",
        "yehud",
        "lod",
        "ramla",
        "kiryat gat",
        "kiryat ono",
        "kiryat bialik",
        "kiryat motzkin",
        "nof hagalil",
        "nof ha'galil",
        "nazareth illit",
        "karmiel",
        "akko",
        "acre",
        "tiberias",
        "afula",
        "hadera",
        "kfar yona",
        "even yehuda",
        "kadima",
        "yavne",
        "gedera",
        "ramat hasharon",
        "ramat ha'sharon",
        "shoham",
        "ariel",
        "ma'alot",
        "maalot",
        "dimona",
        "misgav",
        "tefen",
        # revision 3: short forms
        "tlv",
        # Hebrew spellings that the official list writes differently
        "תל אביב",
        "תל-אביב",
        "תל אביב-יפו",
        'ת"א',
    }
)

# A leading-words match is dropped when the next word marks a street or a company
# ("Jaffa Road", "Ariel Corp"), revision 3.
_STREET_OR_COMPANY_WORDS: frozenset[str] = frozenset(
    {
        "road", "rd", "street", "st", "avenue", "ave", "boulevard", "blvd", "lane", "hill",
        "way", "square", "corp", "corporation", "inc", "ltd", "llc", "plc", "gmbh", "group",
        "labs", "technologies",
    }
)  # fmt: skip
_MAX_LEADING_WORDS = 5


# English locality names that are also common places or words abroad. They are weak: they
# count only with other Israeli context. (Every English name from the official list is weak
# anyway; these are the ones that are not in the list under that spelling.)
AMBIGUOUS_NAMES: frozenset[str] = frozenset({"arad", "nazareth", "carmel", "eden", "omer"})

_IL = "il"

# US states and DC: names, and two-letter codes. Not "IL" (also Israel's code), and not "ME" or
# "DE" (also the Middle East and Germany), revision 3.
_US_NAMES: frozenset[str] = frozenset(
    {
        "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut",
        "delaware", "florida", "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa",
        "kansas", "kentucky", "louisiana", "maine", "maryland", "massachusetts", "michigan",
        "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada",
        "new hampshire", "new jersey", "new mexico", "new york", "north carolina",
        "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
        "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont", "virginia",
        "washington", "west virginia", "wisconsin", "wyoming", "district of columbia",
        "usa", "us", "u.s.", "u.s.a.", "united states", "united states of america",
    }
)  # fmt: skip
_US_CODES: frozenset[str] = frozenset(
    {
         "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "FL", "GA", "HI", "ID", "IN", "IA",
         "KS", "KY", "LA", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH",
         "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX",
         "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
    }
)  # fmt: skip

# Locations are separated by slashes, semicolons, pipes and " or "; commas and parentheses
# separate the parts of one location.
_LOCATION_SPLIT = re.compile(r"\s*[/;|]\s*|\s+or\s+", re.IGNORECASE)
_PART_SPLIT = re.compile(r"\s*[,()]\s*")
_HYPHEN_SPLIT = re.compile(r"\s*[-–—]\s*")
_SPACES = re.compile(r"\s+")
_HEBREW = re.compile("[א-ת]")
# Niqqud and cantillation marks, but not maqaf (U+05BE), which is a hyphen.
_HEBREW_MARKS = re.compile("[֑-ֽֿ-ׇ]")


@lru_cache(maxsize=8192)
def normalise_place(text: str) -> str:
    """Casefold, trim and collapse whitespace; unify quote marks; drop Hebrew vowel marks."""
    cleaned = _HEBREW_MARKS.sub("", text).replace("־", "-").replace("״", '"')
    cleaned = cleaned.replace("’", "'").replace("׳", "'").replace("`", "'").strip(" .\t\n")
    return _SPACES.sub(" ", cleaned).casefold()


def _load_localities(filename: str) -> frozenset[str]:
    resource = files("job_radar.feeds").joinpath(filename)
    lines = resource.read_text(encoding="utf-8").splitlines()
    return frozenset(line for line in lines if line and not line.startswith("#"))


# Hebrew names are sure; English names (including generated spelling variants) are weak.
HEBREW_LOCALITIES: frozenset[str] = _load_localities("israeli_localities_he.txt")
ENGLISH_LOCALITIES: frozenset[str] = _load_localities("israeli_localities_en.txt")


@dataclass(slots=True, frozen=True)
class _Hit:
    """A known place name found in a location part."""

    name: str
    sure: bool
    immune: bool  # Hebrew names and country names are not vetoed by a US marker


@lru_cache(maxsize=8192)
def _exact(name: str) -> _Hit | None:
    if name in COUNTRY_NAMES:
        return _Hit(name, sure=True, immune=True)
    if name == _IL or name in AMBIGUOUS_NAMES:
        return _Hit(name, sure=False, immune=False)
    if name in ALIASES:
        return _Hit(name, sure=True, immune=_HEBREW.search(name) is not None)
    if name in HEBREW_LOCALITIES:
        return _Hit(name, sure=True, immune=True)
    if name in ENGLISH_LOCALITIES:
        return _Hit(name, sure=False, immune=False)
    return None


def _leading(name: str) -> _Hit | None:
    """The whole name, else up to 5 leading words, longest first, down to one word.

    A leading-words match followed by a street or company word ("Jaffa Road") is dropped.
    """
    hit = _exact(name)
    if hit is not None:
        return hit
    words = name.split(" ")
    for count in range(min(len(words) - 1, _MAX_LEADING_WORDS), 0, -1):
        hit = _exact(" ".join(words[:count]))
        if hit is not None:
            return None if words[count] in _STREET_OR_COMPANY_WORDS else hit
    return None


@lru_cache(maxsize=8192)
def _hits(name: str) -> tuple[_Hit, ...]:
    """Known places in one normalised part: whole (hyphens as spaces) first, then hyphen pieces."""
    hit = _exact(name) or _exact(_HYPHEN_SPLIT.sub(" ", name))
    if hit is not None:
        return (hit,)
    pieces = _HYPHEN_SPLIT.split(name)
    return tuple(hit for hit in map(_leading, pieces) if hit is not None)


def _has_us_marker(parts: list[str]) -> bool:
    """A US state, state code, "USA" or "United States" in any part or hyphen piece."""
    return any(
        piece.strip() in _US_CODES or normalise_place(piece) in _US_NAMES
        for part in parts
        for piece in _HYPHEN_SPLIT.split(part)
    )


def is_in_israel(location: str, *, company_is_israeli: bool = False) -> bool:
    """True if the location text names Israel or an Israeli place.

    A country name, a Hebrew locality or an alias is enough. A weak name ("IL", an ambiguous
    name such as "Arad", or an English name from the official list such as "Dalton") needs
    other context in the same location: a sure name, a different weak name, or
    ``company_is_israeli``. A US state, state code, "USA" or "United States" in the same
    location removes English-script names.
    """
    # Collapse whitespace first: the split regexes backtrack on long whitespace runs.
    for one_location in _LOCATION_SPLIT.split(_SPACES.sub(" ", location)):
        parts = _PART_SPLIT.split(one_location)
        vetoed = _has_us_marker(parts)
        weak: set[str] = set()
        for part in parts:
            for hit in _hits(normalise_place(part)):
                if vetoed and not hit.immune:
                    continue
                if hit.sure:
                    return True
                weak.add(hit.name)
        if weak and (len(weak) > 1 or company_is_israeli):
            return True
    return False

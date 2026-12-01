# ruff: noqa: RUF001  # Hebrew letters and quote marks are intended here
"""Decide whether a raw location text is in Israel (yes or no only; nothing is dropped).

Revision 1: "IL" alone is not a place ("Chicago, IL" is Illinois). Place names come from the
country names, the official list of Israeli localities and a few hand-kept English spellings.
"""

import re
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
        # Hebrew spellings that the official list writes differently
        "תל אביב",
        "תל-אביב",
        "תל אביב-יפו",
    }
)

# English locality names that are also common places or words abroad. They count only with
# other Israeli context. Hebrew-script names are never ambiguous.
AMBIGUOUS_NAMES: frozenset[str] = frozenset(
    {
        "arad",
        "nazareth",
        "carmel",
        "eden",
        "omer",
        # short official English names that are also words or places abroad
        "adi",
        "alma",
        "amir",
        "dan",
        "dor",
        "eli",
        "elon",
        "mazor",
        "metal",
        "meron",
        "nave",
        "nein",
        "ofer",
        "ora",
        "sasa",
        "tire",
        "tomer",
        "usha",
    }
)

_WEAK_ONLY: frozenset[str] = frozenset({"il"})

# First split: commas, slashes, semicolons, pipes and the word "or".
_PART_SPLIT = re.compile(r"\s*[,/;|]\s*|\s+or\s+", re.IGNORECASE)
# Second split, only when a whole part is not a known place: hyphens ("Tel Aviv - Israel").
_HYPHEN_SPLIT = re.compile(r"\s*[-–—]\s*")
_SPACES = re.compile(r"\s+")


@lru_cache(maxsize=8192)
def normalise_place(text: str) -> str:
    """Casefold, trim, collapse whitespace and turn curly quotes and backticks into ``'``."""
    cleaned = text.replace("’", "'").replace("׳", "'").replace("`", "'").strip(" .\t\n")
    return _SPACES.sub(" ", cleaned).casefold()


def _load_localities() -> frozenset[str]:
    resource = files("job_radar.feeds").joinpath("israeli_localities.txt")
    lines = resource.read_text(encoding="utf-8").splitlines()
    return frozenset(line for line in lines if line and not line.startswith("#"))


ISRAELI_LOCALITIES: frozenset[str] = _load_localities()
_SURE_PLACES: frozenset[str] = (ISRAELI_LOCALITIES | ALIASES) - AMBIGUOUS_NAMES
_WEAK_NAMES: frozenset[str] = AMBIGUOUS_NAMES | _WEAK_ONLY


def _names(location: str) -> list[str]:
    """Normalised names of each part; unknown parts are also split on hyphens."""
    names: list[str] = []
    for part in _PART_SPLIT.split(location):
        name = normalise_place(part)
        if not name:
            continue
        if name in _SURE_PLACES or name in _WEAK_NAMES or name in COUNTRY_NAMES:
            names.append(name)
        else:
            names.extend(filter(None, map(normalise_place, _HYPHEN_SPLIT.split(part))))
    return names


def is_in_israel(location: str, *, company_is_israeli: bool = False) -> bool:
    """True if the location text names Israel or an Israeli place.

    A part that is a country name or a plain locality is enough. A weak part ("IL" or an
    ambiguous name such as "Arad") needs other context: a sure part, a different weak name,
    or ``company_is_israeli``.
    """
    weak: set[str] = set()
    for name in _names(location):
        if name in COUNTRY_NAMES or name in _SURE_PLACES:
            return True
        if name in _WEAK_NAMES:
            weak.add(name)
    return bool(weak) and (len(weak) > 1 or company_is_israeli)

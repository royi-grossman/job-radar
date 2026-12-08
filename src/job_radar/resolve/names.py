"""Company-name normalising and fuzzy matching. Pure: no I/O."""

import re
import unicodedata
from collections.abc import Iterable
from functools import cache

from rapidfuzz import fuzz

from job_radar.resolve.models import MatchOutcome, MatchThresholds, NameMatch

_QUOTE_MAP = str.maketrans({"\u05f4": '"', "\u201d": '"', "\u05f3": "'", "\u2019": "'"})

# Legal suffixes, removed as whole words at the end of a name. "israel" is handled below.
LEGAL_SUFFIXES: tuple[str, ...] = (
    "ltd.",
    "ltd",
    "limited",
    "inc.",
    "inc",
    "incorporated",
    "llc",
    "l.l.c.",
    "corp.",
    "corp",
    "corporation",
    "co.",
    "co",
    "gmbh",
    "plc",
    "s.a.",
    "b.v.",
    'בע"מ',
    "בעמ",
    "בע''מ",
    "(israel)",
    "israel",
)

_SUFFIX_END = re.compile(
    r"[\s,]+(?:"
    + "|".join(
        re.escape(s.removesuffix(".")) + r"\.?"
        for s in sorted(LEGAL_SUFFIXES, key=len, reverse=True)
    )
    + r")$"
)
_TRAILING_PUNCTUATION = re.compile(r"[^\w)+#]+$")
_INNER_QUOTES = re.compile(r"(?<=\w)[\"']+(?=\w)")
_HAS_WORD = re.compile(r"\w")
_PUNCTUATION = re.compile(r"(?<![\w+#])[+#]+|[^\w\s+#]|_")
_SPACES = re.compile(r"\s+")


@cache
def normalise_company_name(name: str) -> str:
    """Casefolded, punctuation-free name without trailing legal suffixes."""
    text = unicodedata.normalize("NFKC", name).casefold().translate(_QUOTE_MAP).strip()
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")  # niqqud, accents
    text = _INNER_QUOTES.sub("", text)  # gershayim: בע"מ is one word
    text = _TRAILING_PUNCTUATION.sub("", text)
    while (stripped := _TRAILING_PUNCTUATION.sub("", _SUFFIX_END.sub("", text, count=1))) != text:
        if not _HAS_WORD.search(stripped):
            break  # a suffix is removed only when another word remains
        text = stripped
    return _SPACES.sub(" ", _PUNCTUATION.sub(" ", text)).strip()


_DEFAULT_THRESHOLDS = MatchThresholds()


def _outcome(score: float, t: MatchThresholds) -> MatchOutcome:
    if score >= t.accept_at:
        return MatchOutcome.ACCEPT
    if score >= t.review_at:
        return MatchOutcome.REVIEW
    return MatchOutcome.REJECT


def match_names(a: str, b: str, t: MatchThresholds = _DEFAULT_THRESHOLDS) -> NameMatch:
    """Score two company names (token-set ratio of the normalised names, 0 to 100)."""
    na, nb = normalise_company_name(a), normalise_company_name(b)
    if not na or not nb:
        return NameMatch(0.0, MatchOutcome.REJECT, na, nb)
    score = float(fuzz.token_set_ratio(na, nb))
    return NameMatch(score, _outcome(score, t), na, nb)


def best_match(
    candidate: str, names: Iterable[str], t: MatchThresholds = _DEFAULT_THRESHOLDS
) -> NameMatch:
    """The best match of ``candidate`` among ``names`` (REJECT with score 0 if none usable)."""
    best = NameMatch(0.0, MatchOutcome.REJECT, normalise_company_name(candidate), "")
    for name in names:
        match = match_names(candidate, name, t)
        if match.score > best.score:
            best = match
    return best

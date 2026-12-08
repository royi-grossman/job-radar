"""Minimum years of experience, read from title and body one sentence at a time."""

import re
from functools import cache

from job_radar.classify.matching import HEBREW_END, HEBREW_START, build_matcher
from job_radar.classify.models import Evidence, Field, NormalisedPosting

# Numbers above this are company ages or headcounts, not experience requirements.
_MAX_YEARS = 15

_NUMBER_WORDS: dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "שלוש": 3,
    "ארבע": 4,
    "חמש": 5,
    "שש": 6,
    "שבע": 7,
    "שמונה": 8,
    "תשע": 9,
    "עשר": 10,
}


@cache
def number_value(token: str) -> int | None:
    """Value of a digit string or a one..ten word in English or Hebrew."""
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token.lower())


_ENGLISH_WORDS = "|".join(w for w in _NUMBER_WORDS if w.isascii())
_HEBREW_WORDS = "|".join(w for w in _NUMBER_WORDS if not w.isascii())
_NUM = (
    r"(?:(?<![\d.,])\d{1,2}(?!\d)"
    rf"|(?<![A-Za-z])(?:{_ENGLISH_WORDS})(?![A-Za-z])"
    rf"|{HEBREW_START}(?:{_HEBREW_WORDS}){HEBREW_END})"
)
_YEARS = rf"(?:(?:years?|yrs?)(?![A-Za-z])|(?:שנים|שנות){HEBREW_END})"
_MONTHS = rf"(?:months?(?![A-Za-z])|חודשים{HEBREW_END}|חודש{HEBREW_END})"
_RANGE_SEPARATOR = r"(?:\s*[-\u2013\u2014]\s*|\s+(?:to|עד)\s+)"

# One alternation, so the leftmost form wins ("up to 2 years" is not read as "2 years").
_YEARS_PATTERN = re.compile(
    rf"(?P<upto>(?:(?<![A-Za-z])up\s+to|{HEBREW_START}עד)\s+(?:{_NUM}\s*{_YEARS}|שנתיים{HEBREW_END}))"
    rf"|(?P<none>(?<![A-Za-z])no\s+experience|{HEBREW_START}ללא\s+ניסיון|{HEBREW_START}אין\s+צורך\s+בניסיון)"
    rf"|(?P<months>{_NUM}\s*{_MONTHS}|{HEBREW_START}חצי\s+שנה{HEBREW_END})"
    rf"|(?P<range>(?P<low>{_NUM}){_RANGE_SEPARATOR}{_NUM}\s*\+?\s*{_YEARS})"
    rf"|(?P<plus>(?P<plus_n>{_NUM})(?:\s*\+|\s+plus|\s+or\s+more)\s*{_YEARS})"
    rf"|(?P<bare>(?P<bare_n>{_NUM})\s*{_YEARS})"
    rf"|(?P<one>{HEBREW_START}שנת\s+ניסיון|{HEBREW_START}ניסיון\s+של\s+שנה{HEBREW_END}|{HEBREW_START}שנה\s+(?:של\s+)?ניסיון)"
    rf"|(?P<two>{HEBREW_START}שנתיים{HEBREW_END})",
    re.IGNORECASE,
)
# Requirement-shaped forms count without an experience word in the sentence.
_SELF_SUFFICIENT = ("range", "plus")

_SENTENCE_END = re.compile(r"\n|[.;\u2022\u00b7](?=\s|$)")
_EXPERIENCE = build_matcher(("exp", "experience", "experienced", "ניסיון", "נסיון"))
_NICE_TO_HAVE = build_matcher(
    ("advantage", "a plus", "nice to have", "preferred", "bonus", "יתרון", "רצוי")
)


def _sentences(text: str) -> list[tuple[int, str]]:
    """Sentences with their start offsets."""
    result: list[tuple[int, str]] = []
    start = 0
    for m in _SENTENCE_END.finditer(text):
        result.append((start, text[start : m.start()]))
        start = m.end()
    result.append((start, text[start:]))
    return result


def _without_nice_to_have(sentence: str) -> str:
    """Blank the comma-clauses that mark something as optional; offsets stay the same."""
    clauses = sentence.split(",")
    if not any(_NICE_TO_HAVE.first(c) for c in clauses):
        return sentence
    return ",".join(" " * len(c) if _NICE_TO_HAVE.first(c) else c for c in clauses)


def _value(m: re.Match[str]) -> int | None:
    if m["upto"] is not None or m["none"] is not None or m["months"] is not None:
        return 0
    if m["range"] is not None:
        return number_value(m["low"])
    if m["plus"] is not None:
        return number_value(m["plus_n"])
    if m["bare"] is not None:
        return number_value(m["bare_n"])
    if m["one"] is not None:
        return 1
    return 2 if m["two"] is not None else None


def _candidates(field: Field, text: str) -> list[tuple[int, Evidence]]:
    found: list[tuple[int, Evidence]] = []
    for offset, sentence in _sentences(text):
        mentions_experience = _EXPERIENCE.first(sentence) is not None
        for m in _YEARS_PATTERN.finditer(_without_nice_to_have(sentence)):
            if not mentions_experience and not any(m[g] is not None for g in _SELF_SUFFICIENT):
                continue
            value = _value(m)
            if value is None or value > _MAX_YEARS:
                continue
            start, end = offset + m.start(), offset + m.end()
            found.append((value, Evidence("min_years", field, start, end, text[start:end])))
    return found


def find_min_years(p: NormalisedPosting) -> tuple[int | None, Evidence | None]:
    """The largest year count the posting asks for; on a tie the earliest match wins."""
    best: tuple[int, Evidence] | None = None
    for field, text in ((Field.TITLE, p.title), (Field.BODY, p.body_text)):
        for value, evidence in _candidates(field, text):
            if best is None or value > best[0]:
                best = (value, evidence)
    return (None, None) if best is None else best

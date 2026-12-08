"""Seniority from title and body: senior wording in the title, entry wording anywhere."""

import re

from job_radar.classify.matching import build_matcher, hebrew_words, latin_words
from job_radar.classify.models import Evidence, Field, NormalisedPosting, Seniority
from job_radar.classify.sections import SectionKind, line_kinds

_SENIOR_TERMS = (
    "senior",
    "sr",
    "sr.",
    "lead",
    "team lead",
    "tech lead",
    "principal",
    "staff",
    "architect",
    "head of",
    "manager",
    "director",
    "VP",
    "chief",
    "expert",
    "בכיר",
    "בכירה",
    "ראש צוות",
    "מוביל",
    "מובילה",
    "ארכיטקט",
    "ארכיטקטית",
    "מנהל",
    "מנהלת",
    "ראש תחום",
)
# Wording that marks an entry-level posting in the title or the body.
_ENTRY_TERMS = (
    "jr",
    "jr.",
    "new grad",
    "entry level",
    "entry-level",
    "intern",
    "internship",
    "student",
    "no experience",
    "ללא ניסיון",
    "אין צורך בניסיון",
    "משרת סטודנט",
    "סטודנט",
    "סטודנטית",
    "מתמחה",
)
# In a title, junior and graduate wording is entry wording, plurals included.
_TITLE_ONLY_TERMS = (
    "junior",
    "juniors",
    "interns",
    "students",
    "graduate",
    "graduates",
    "grad",
    "ג'וניור",
    "ג'וניורית",
    "ג'וניורים",
    "סטודנטים",
    "סטודנטיות",
    "בוגר",
    "בוגרת",
    "בוגרי",
    "בוגרים",
)
# In the body, "junior" and graduate wording only counts in set phrases: "junior colleagues"
# or "graduate of a CS program" (a degree requirement) are not an entry-level posting.
_BODY_JUNIOR_PHRASES = (
    "junior position",
    "junior role",
    "junior level",
    "junior-level",
    "suitable for juniors",
    "juniors are welcome",
    "משרת ג'וניור",
    "תפקיד ג'וניור",
    "מתאים לג'וניורים",
    "מתאימה לג'וניורים",
    "מתאים לג'וניור",
    "מתאימה לג'וניור",
    "ג'וניורים מוזמנים",
)
_BODY_GRADUATE_TERMS = (
    "recent graduate",
    "fresh graduate",
    "graduate program",
    "בוגר טרי",
    "בוגרת טרייה",
    "בוגרים טריים",
    "בוגרי תואר טריים",
    "לבוגרים",
    "משרת בוגר",
    "משרה לבוגרים",
)
_SENIOR = build_matcher(_SENIOR_TERMS)
_TITLE_ENTRY = build_matcher((*_ENTRY_TERMS, *_TITLE_ONLY_TERMS))
_BODY_ENTRY = build_matcher((*_ENTRY_TERMS, *_BODY_GRADUATE_TERMS, *_BODY_JUNIOR_PHRASES))

# Wording that mentions junior people without being a junior position: mentoring them,
# or a posting open to every level. These spans are blanked before entry wording is read.
_LATIN_HELPING = ("mentor", "mentoring", "coach", "guide", "lead", "manage", "train", "supervise")
_LATIN_JUNIORS = (
    "junior",
    "juniors",
    "graduate",
    "graduates",
    "intern",
    "interns",
    "student",
    "students",
)
_HEBREW_HELPING = ("חניכת", "להנחות", "הנחיית", "ניהול", "הובלת", "לחנוך")
_HEBREW_JUNIORS = ("ג'וניור", "ג'וניורים", "בוגרים", "סטודנטים", "מתמחים", "מפתחים צעירים")
_OPEN_TO_ALL_LATIN = ("junior and senior", "senior and junior", "all levels")
_OPEN_TO_ALL_HEBREW = ("כל הרמות",)
# Up to four words may sit between the helping word and the junior word.
# Separators and words use disjoint character classes, so a failed match never retries
# the same text in several ways (long runs of "-" must stay fast).
_LATIN_GAP = r"(?:[^\w\n'-]+[\w'-]+){0,4}?[^\w\n'-]+"
_HEBREW_GAP = r"(?:[^\w\n'\"-]+[\w'\"-]+){0,4}?[^\w\n'\"-]+"
_NOT_ENTRY: tuple[re.Pattern[str], ...] = (
    re.compile(
        f"{latin_words(_LATIN_HELPING)}{_LATIN_GAP}{latin_words(_LATIN_JUNIORS)}", re.IGNORECASE
    ),
    re.compile(f"{hebrew_words(_HEBREW_HELPING)}{_HEBREW_GAP}{hebrew_words(_HEBREW_JUNIORS)}"),
    re.compile(latin_words(_OPEN_TO_ALL_LATIN), re.IGNORECASE),
    re.compile(hebrew_words(_OPEN_TO_ALL_HEBREW)),
)


def _blank_not_entry(text: str) -> str:
    """Blank wording that is not entry evidence; spaces keep every offset the same.

    Covers mentoring and all-levels wording, and whole "nice to have" sections.
    """
    lines = line_kinds(text)
    if any(kind == SectionKind.NICE_TO_HAVE for _, _, kind in lines):
        text = "\n".join(
            " " * len(line) if kind == SectionKind.NICE_TO_HAVE else line for _, line, kind in lines
        )
    for pattern in _NOT_ENTRY:
        text = pattern.sub(lambda m: " " * len(m.group()), text)
    return text


def _evidence(field: Field, text: str, span: tuple[int, int]) -> Evidence:
    start, end = span
    return Evidence("seniority", field, start, end, text[start:end])


def find_seniority(p: NormalisedPosting) -> tuple[Seniority, Evidence | None]:
    """Senior wording in the title wins; otherwise entry wording in the title, then the body."""
    senior = _SENIOR.first(p.title)
    if senior is not None:
        return Seniority.SENIOR, _evidence(Field.TITLE, p.title, senior)
    entry = _TITLE_ENTRY.first(_blank_not_entry(p.title))
    if entry is not None:
        return Seniority.ENTRY, _evidence(Field.TITLE, p.title, entry)
    entry = _BODY_ENTRY.first(_blank_not_entry(p.body_text))
    if entry is not None:
        return Seniority.ENTRY, _evidence(Field.BODY, p.body_text, entry)
    return Seniority.UNKNOWN, None

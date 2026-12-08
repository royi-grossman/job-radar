"""Whole-word term matching for Latin and Hebrew text."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

HEBREW_LETTERS = "\u05d0-\u05ea"
# One-letter Hebrew prefixes that may sit in front of a word: the, and, to, in, from, that.
HEBREW_PREFIX = "[\u05d4\u05d5\u05dc\u05d1\u05de\u05e9]{0,2}"
HEBREW_START = f"(?<![{HEBREW_LETTERS}])"
HEBREW_END = f"(?![{HEBREW_LETTERS}])"
LATIN_START = "(?<![A-Za-z0-9_])"
LATIN_END = "(?![A-Za-z0-9_])"

_HEBREW_LETTER = re.compile(f"[{HEBREW_LETTERS}]")


def _alternation(terms: Iterable[str]) -> str:
    # Longest first, so "full stack" wins over "stack" at the same position.
    return "|".join(re.escape(t) for t in sorted(set(terms), key=lambda t: (-len(t), t)))


def hebrew_words(terms: Iterable[str]) -> str:
    """Regex source for Hebrew terms: whole tokens, optionally behind prefix letters."""
    return f"{HEBREW_START}{HEBREW_PREFIX}(?:{_alternation(terms)}){HEBREW_END}"


def latin_words(terms: Iterable[str]) -> str:
    """Regex source for Latin terms: whole words."""
    return f"{LATIN_START}(?:{_alternation(terms)}){LATIN_END}"


@dataclass(slots=True, frozen=True)
class TermMatcher:
    """Finds lexicon terms in text; spans cover the term itself, not its Hebrew prefix."""

    patterns: tuple[re.Pattern[str], ...]

    def spans(self, text: str) -> list[tuple[int, int]]:
        """All non-overlapping hits, ordered by start (longer first on ties)."""
        found: list[tuple[int, int]] = []
        for pattern in self.patterns:
            found.extend(m.span("hit") for m in pattern.finditer(text))
        found.sort(key=lambda span: (span[0], -span[1]))
        return found

    def first(self, text: str) -> tuple[int, int] | None:
        spans = self.spans(text)
        return spans[0] if spans else None


def build_matcher(terms: Iterable[str], *, exact_case: Iterable[str] = ()) -> TermMatcher:
    """Compile a matcher. Latin terms ignore case, except those listed in `exact_case`."""
    latin: list[str] = []
    hebrew: list[str] = []
    for term in terms:
        (hebrew if _HEBREW_LETTER.search(term) else latin).append(term)
    patterns: list[re.Pattern[str]] = []
    if latin:
        patterns.append(
            re.compile(f"{LATIN_START}(?P<hit>{_alternation(latin)}){LATIN_END}", re.IGNORECASE)
        )
    if hebrew:
        patterns.append(
            re.compile(f"{HEBREW_START}{HEBREW_PREFIX}(?P<hit>{_alternation(hebrew)}){HEBREW_END}")
        )
    exact = tuple(exact_case)
    if exact:
        patterns.append(re.compile(f"{LATIN_START}(?P<hit>{_alternation(exact)}){LATIN_END}"))
    return TermMatcher(tuple(patterns))

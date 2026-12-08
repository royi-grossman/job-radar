"""One spelling for Hebrew and English posting text, so every rule sees the same input."""

import re
import unicodedata

from job_radar.classify.models import NormalisedPosting, PostingForClassify

_HEBREW = "\u05d0-\u05ea"

# Niqqud and cantillation marks. Maqaf (U+05BE) is not in this set; it becomes a hyphen.
_MARKS = re.compile("[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]")
# NUL, zero-width space, BOM and the bidirectional control characters.
_INVISIBLE = re.compile("[\x00\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_LINE_BREAKS = re.compile("\r\n|[\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")
_SPACES = re.compile(r"[^\S\n]+")
_PUNCTUATION = str.maketrans(
    {
        "\u05be": "-",
        "\u05f3": "'",
        "\u2019": "'",
        "\u2018": "'",
        "`": "'",
        "\u00b4": "'",
        "\u05f4": '"',
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
    }
)
_FINAL_TO_MEDIAL = str.maketrans("\u05da\u05dd\u05df\u05e3\u05e5", "\u05db\u05de\u05e0\u05e4\u05e6")
_GENDERED_SLASH = re.compile(
    rf"(?<![{_HEBREW}])([{_HEBREW}]+)[^\S\n]*/[^\S\n]*(\u05d9\u05ea|\u05d5\u05ea|\u05ea|\u05d4)(?![{_HEBREW}])"
)
_PLURAL_MASCULINE = "\u05d9\u05dd"
_PLURAL_FEMININE = "\u05d5\u05ea"


def _expand_gendered(match: re.Match[str]) -> str:
    word, suffix = match.group(1), match.group(2)
    if suffix == _PLURAL_FEMININE and word.endswith(_PLURAL_MASCULINE):
        feminine = word[:-2] + suffix
    else:
        feminine = word[:-1] + word[-1].translate(_FINAL_TO_MEDIAL) + suffix
    return f"{word} {feminine}"


def normalise(text: str) -> str:
    """Return the text in the one spelling the rules expect. Idempotent."""
    if not text:
        return ""
    # Quotes first: NFKC would turn the acute accent into a space plus a combining mark.
    text = unicodedata.normalize("NFKC", text.translate(_PUNCTUATION))
    text = _INVISIBLE.sub("", text)
    text = _MARKS.sub("", text)
    # Removing marks can leave characters that now compose, so compose once more.
    text = unicodedata.normalize("NFKC", text)
    # Repeat until nothing changes, so a second pass never finds a new slash form.
    text, count = _GENDERED_SLASH.subn(_expand_gendered, text)
    while count:
        text, count = _GENDERED_SLASH.subn(_expand_gendered, text)
    text = _LINE_BREAKS.sub("\n", text)
    text = _SPACES.sub(" ", text)
    return "\n".join(line.strip() for line in text.split("\n"))


def normalise_posting(p: PostingForClassify) -> NormalisedPosting:
    return NormalisedPosting(title=normalise(p.title), body_text=normalise(p.body_text))

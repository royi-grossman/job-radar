"""One spelling for Hebrew and English posting text, so every rule sees the same input."""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from job_radar.classify.models import NormalisedPosting, PostingForClassify

_HEBREW = "\u05d0-\u05ea"

# Niqqud and cantillation marks. Maqaf (U+05BE) is not in this set; it becomes a hyphen.
_MARKS = re.compile("[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]")
# NUL, zero-width space, BOM and the bidirectional control characters.
_INVISIBLE = re.compile("[\x00\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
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


@dataclass(slots=True, frozen=True)
class MappedText:
    """Normalised text plus, for each of its characters, where it came from.

    ``spans[i]`` is the ``[start, end)`` range of the original text that produced
    ``text[i]``. Characters made from one original range (an expanded gendered slash form, an
    NFKC expansion) all carry that whole range.
    """

    text: str
    spans: tuple[tuple[int, int], ...]


type _Spans = list[tuple[int, int]]


def _union(spans: _Spans) -> tuple[int, int]:
    return min(start for start, _ in spans), max(end for _, end in spans)


def _sub_mapped(
    text: str,
    spans: _Spans,
    pattern: re.Pattern[str],
    repl: Callable[[re.Match[str]], str] | str,
) -> tuple[str, _Spans, int]:
    """``pattern.subn`` that also carries the spans: a replacement takes its match's range."""
    pieces: list[str] = []
    out: _Spans = []
    last = 0
    count = 0
    for match in pattern.finditer(text):
        begin, end = match.span()
        pieces.append(text[last:begin])
        out.extend(spans[last:begin])
        new = repl(match) if callable(repl) else repl
        if new:
            pieces.append(new)
            out.extend([_union(spans[begin:end])] * len(new))
        last = end
        count += 1
    if not count:
        return text, spans, 0
    pieces.append(text[last:])
    out.extend(spans[last:])
    return "".join(pieces), out, count


def _nfkc_mapped(text: str, spans: _Spans) -> tuple[str, _Spans]:
    """NFKC with spans. Each base character and its combining marks are composed together.

    Composition across several base characters (Hangul jamo, some Indic vowel signs) is not
    local; then the result is still exact, but every character carries the whole range.
    """
    expected = unicodedata.normalize("NFKC", text)
    if not text:
        return expected, spans
    pieces: list[str] = []
    out: _Spans = []
    begin = 0
    for index in range(1, len(text) + 1):
        if index < len(text) and unicodedata.combining(text[index]):
            continue
        piece = unicodedata.normalize("NFKC", text[begin:index])
        pieces.append(piece)
        out.extend([_union(spans[begin:index])] * len(piece))
        begin = index
    if "".join(pieces) == expected:
        return expected, out
    return expected, [_union(spans)] * len(expected)


def normalise_with_map(text: str) -> MappedText:
    """``normalise(text)`` together with the original range of every character.

    Removed characters (niqqud, invisible marks, collapsed spaces) map to nothing.
    ``normalise`` stays the function the rules use; tests tie the two together.
    """
    if not text:
        return MappedText("", ())
    spans: _Spans = [(i, i + 1) for i in range(len(text))]
    text, spans = _nfkc_mapped(text.translate(_PUNCTUATION), spans)
    text, spans, _ = _sub_mapped(text, spans, _INVISIBLE, "")
    text, spans, _ = _sub_mapped(text, spans, _MARKS, "")
    text, spans = _nfkc_mapped(text, spans)
    text, spans, count = _sub_mapped(text, spans, _GENDERED_SLASH, _expand_gendered)
    while count:
        text, spans, count = _sub_mapped(text, spans, _GENDERED_SLASH, _expand_gendered)
    text, spans, _ = _sub_mapped(text, spans, _LINE_BREAKS, "\n")
    text, spans, _ = _sub_mapped(text, spans, _SPACES, " ")
    pieces: list[str] = []
    out: _Spans = []
    offset = 0
    for index, line in enumerate(text.split("\n")):
        if index:
            pieces.append("\n")
            out.append(spans[offset])
            offset += 1
        stripped = line.strip()
        lead = len(line) - len(line.lstrip())
        pieces.append(stripped)
        out.extend(spans[offset + lead : offset + lead + len(stripped)])
        offset += len(line)
    return MappedText("".join(pieces), tuple(out))


def original_range(mapped: MappedText, start: int, end: int) -> tuple[int, int]:
    """The original range covering ``mapped.text[start:end]``.

    It runs from the first character's start to the last character's end, so it also takes
    in removed characters (niqqud, invisible marks) lying between them.
    """
    if not 0 <= start < end <= len(mapped.spans):
        raise ValueError(
            f"span {start}:{end} is empty or outside the text of {len(mapped.spans)} characters"
        )
    covered = mapped.spans[start:end]
    return min(s for s, _ in covered), max(e for _, e in covered)


def normalise_posting(p: PostingForClassify) -> NormalisedPosting:
    return NormalisedPosting(title=normalise(p.title), body_text=normalise(p.body_text))

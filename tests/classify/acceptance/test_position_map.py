# ruff: noqa: RUF001
"""Mapping positions in the normalised text back to the original text."""

import dataclasses
import json
import random
from collections.abc import Iterator
from pathlib import Path

import pytest

from job_radar.classify.api import (
    Field,
    MappedText,
    PostingForClassify,
    RulesStage,
    normalise,
    normalise_with_map,
    original_range,
    run_chain,
)
from job_radar.feeds.models import Ats
from job_radar.feeds.parsers import PARSERS

from .support import EXAMPLE_POSTINGS
from .test_normalise import ALL_TEXTS

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "feeds"
FEED_FILES = {
    Ats.GREENHOUSE: "greenhouse_jobs.json",
    Ats.COMEET: "comeet_positions.json",
    Ats.LEVER: "lever_postings.json",
}

PIECES = [
    "מפתח/ת", "מפתחים/ות", "בוגר/ת", "מפתח / ת", "מפתח/ת/ה", "דרוש/ה", "סטודנט/ית",
    "שָׁלוֹם", "בְּרֵאשִׁ֖ית", "מפתח\u05beתוכנה", "ג\u05f3וניור", "מנכ\u05f4ל",
    "ﬁnd", "ﬂow", "Ｐｙｔｈｏｎ", "①", "‘a’", "“b”", "„c”", "`d`", "´e´", "it\u2019s",
    "\u200f", "\ufeff", "\x00", "\u200b", "a\u202ab", "\r\n", "\r", "\n", "\n\n", "  ", "   \t ",
    " ", "\u00a0", "\u2028", "Backend", "Software Engineer", "5+ years of experience",
    "ניסיון של שנתיים", "ללא ניסיון", "junior", "senior", "־", "-", "/", "ם", "ך", "e\u0301",
    "ה", "ת", "x",
]  # fmt: skip


def _generated(count: int, seed: int = 1234) -> list[str]:
    rng = random.Random(seed)
    return [
        "".join(
            rng.choice(PIECES) + rng.choice(["", "", " ", "  "]) for _ in range(rng.randint(1, 14))
        )
        for _ in range(count)
    ]


def _feed_postings() -> Iterator[tuple[str, str]]:
    for ats, name in FEED_FILES.items():
        for posting in PARSERS[ats].parse("examplelabs", (FIXTURES / name).read_bytes()):
            yield posting.title, posting.body_text


EXTRA_POSTINGS = [
    ("מפתח/ת Backend ג'וניור", "דרישות:\nניסיון של שנתיים ב-Python\nיתרון: Go"),
    ("בוגר/ת מדעי המחשב - מפתחים/ות", "ללא ניסיון\nמשרת סטודנט\r\nמפתח/ת/ה"),
    ("Ｊunior ﬁnal Developer", "0-2 years of experience\u200f with Ｐｙｔｈｏｎ  and   Go"),
    ("שָׁלוֹם מפתח/ת", "2–4 years experience; בְּרֵאשִׁית"),
]
POSTINGS = [*EXAMPLE_POSTINGS, *EXTRA_POSTINGS, *_feed_postings()]
TEXTS = [
    *ALL_TEXTS,
    *(t for pair in POSTINGS for t in pair),
    *_generated(300),
    json.dumps({"k": "מפתח/ת"}, ensure_ascii=False),
]


@pytest.mark.parametrize("text", TEXTS)
def test_mapped_text_equals_normalise_and_spans_are_consistent(text: str) -> None:
    mapped = normalise_with_map(text)
    assert isinstance(mapped, MappedText)
    assert mapped.text == normalise(text)
    assert len(mapped.spans) == len(mapped.text)
    starts = [start for start, _ in mapped.spans]
    assert starts == sorted(starts)
    for start, end in mapped.spans:
        assert 0 <= start <= end <= len(text)


def test_empty_text_has_no_spans() -> None:
    mapped = normalise_with_map("")
    assert mapped.text == ""
    assert mapped.spans == ()
    with pytest.raises(ValueError):
        original_range(mapped, 0, 1)


def test_a_text_that_normalises_to_nothing() -> None:
    mapped = normalise_with_map("\u200f\ufeff\x00")
    assert mapped.text == ""
    assert mapped.spans == ()


def test_mapped_text_is_a_frozen_slotted_dataclass() -> None:
    mapped = normalise_with_map("abc")
    assert dataclasses.is_dataclass(mapped)
    assert not hasattr(mapped, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        mapped.text = "x"  # type: ignore[misc]


def test_plain_text_maps_one_to_one() -> None:
    mapped = normalise_with_map("Hello")
    assert mapped.text == "Hello"
    assert mapped.spans == ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5))


def test_a_gendered_slash_form_maps_every_character_to_the_whole_form() -> None:
    text = "מפתח/ת Backend"
    mapped = normalise_with_map(text)
    assert mapped.text == "מפתח מפתחת Backend"
    assert set(mapped.spans[:10]) == {(0, 6)}
    assert mapped.spans[-1] == (len(text) - 1, len(text))
    assert original_range(mapped, 0, 4) == (0, 6)  # the first word
    assert original_range(mapped, 5, 10) == (0, 6)  # the generated feminine word
    assert original_range(mapped, 0, 10) == (0, 6)
    assert original_range(mapped, 11, 18) == (7, 14)  # "Backend"


def test_plural_slash_form_with_final_letters_maps_whole() -> None:
    text = "מפתחים/ות"
    mapped = normalise_with_map(text)
    assert mapped.text == "מפתחים מפתחות"
    assert set(mapped.spans) == {(0, len(text))}


def test_a_ligature_maps_both_letters_to_the_one_character() -> None:
    mapped = normalise_with_map("ﬁx")
    assert mapped.text == "fix"
    assert mapped.spans == ((0, 1), (0, 1), (1, 2))


def test_full_width_letters_map_one_to_one() -> None:
    mapped = normalise_with_map("Ｐｙ")
    assert mapped.text == "Py"
    assert mapped.spans == ((0, 1), (1, 2))


def test_niqqud_and_invisible_marks_are_skipped_and_fall_inside_a_highlight() -> None:
    text = "ש\u05b8לום\u200f x"
    mapped = normalise_with_map(text)
    assert mapped.text == "שלום x"
    assert mapped.spans[0][0] == 0
    assert mapped.spans[1][0] == 2  # ל after the niqqud
    start, end = original_range(mapped, 0, 4)
    assert (start, end) == (0, 5)  # the whole word, marks between letters included
    assert text[start:end] == "ש\u05b8לום"
    assert original_range(mapped, 0, 3) == (0, 4)


def test_repeated_spaces_and_crlf() -> None:
    mapped = normalise_with_map("a   b")
    assert mapped.text == "a b"
    assert mapped.spans[0] == (0, 1)
    assert mapped.spans[2] == (4, 5)
    assert original_range(mapped, 0, 3) == (0, 5)
    crlf = normalise_with_map("a\r\nb")
    assert crlf.text == "a\nb"
    assert crlf.spans[0] == (0, 1)
    assert crlf.spans[2] == (3, 4)
    assert crlf.spans[1][0] == 1
    assert crlf.spans[1][1] <= 3


def test_leading_and_trailing_blanks_of_a_line_are_dropped() -> None:
    mapped = normalise_with_map("  ab  \n  cd ")
    assert mapped.text == "ab\ncd"
    assert original_range(mapped, 0, 2) == (2, 4)
    assert original_range(mapped, 3, 5) == (9, 11)


@pytest.mark.parametrize("span", [(3, 3), (4, 2), (-1, 2), (0, 99), (99, 100), (0, 6)])
def test_original_range_rejects_empty_or_out_of_range_spans(span: tuple[int, int]) -> None:
    mapped = normalise_with_map("hello")
    with pytest.raises(ValueError):
        original_range(mapped, *span)


def test_original_range_runs_from_the_first_start_to_the_last_end() -> None:
    mapped = normalise_with_map("one  two")
    assert original_range(mapped, 0, 3) == (0, 3)
    assert original_range(mapped, 4, 7) == (5, 8)
    assert original_range(mapped, 0, 7) == (0, 8)


@pytest.mark.parametrize("text", TEXTS[:80])
def test_any_normalised_range_maps_inside_the_original_and_in_order(text: str) -> None:
    mapped = normalise_with_map(text)
    size = len(mapped.text)
    if size < 2:
        return
    rng = random.Random(len(text))
    for _ in range(10):
        start = rng.randrange(size - 1)
        end = rng.randrange(start + 1, size + 1)
        first, last = original_range(mapped, start, end)
        assert 0 <= first <= last <= len(text)
        inner_first, _ = original_range(mapped, start, start + 1)
        assert first <= inner_first


def test_every_evidence_item_maps_to_a_range_that_still_contains_it() -> None:
    checked = 0
    for title, body in POSTINGS:
        facts = run_chain(PostingForClassify(title, body), [RulesStage()])
        for item in facts.evidence:
            original = title if item.field is Field.TITLE else body
            mapped = normalise_with_map(original)
            assert mapped.text[item.start : item.end] == item.text
            start, end = original_range(mapped, item.start, item.end)
            assert 0 <= start < end <= len(original)
            assert item.text in normalise(original[start:end]), (original, item)
            checked += 1
    assert checked >= 20


def test_evidence_in_a_gendered_title_covers_the_whole_slash_form() -> None:
    title = "בוגר/ת מדעי המחשב - מפתחים/ות"
    facts = run_chain(PostingForClassify(title, ""), [RulesStage()])
    mapped = normalise_with_map(title)
    for item in facts.evidence:
        if item.field is Field.TITLE and "מפתח" in item.text:
            start, end = original_range(mapped, item.start, item.end)
            assert "מפתחים/ות" in title[start:end]
            return
    pytest.skip("no title evidence for the plural slash form")

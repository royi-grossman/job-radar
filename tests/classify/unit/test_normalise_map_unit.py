# ruff: noqa: RUF001
import random

import pytest

from job_radar.classify.api import (
    MappedText,
    PostingForClassify,
    RulesStage,
    normalise,
    normalise_with_map,
    original_range,
    run_chain,
)

ALPHABET = [
    "a", "B", " ", "  ", "\n", "\r\n", "\t", "\u00a0", "/", "ת", "ה", "מ", "פ", "ת", "ח", "ם",
    "ים", "ות", "\u05b0", "\u05b7", "\u200b", "\u200f", "\ufeff", "\u05be", "\u05f3", "\u2019",
    "\u201c", "ﬁ", "Ａ", "９", "e\u0301", "é", "´", "מפתח/ת", "מפתח / ת", "מפתחים/ות", "1", "-",
]  # fmt: skip


def _random_text(rng: random.Random) -> str:
    return "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 30)))


def _check(text: str) -> MappedText:
    mapped = normalise_with_map(text)
    assert mapped.text == normalise(text)
    assert len(mapped.spans) == len(mapped.text)
    starts = [start for start, _ in mapped.spans]
    assert starts == sorted(starts)
    assert all(0 <= start < end <= len(text) for start, end in mapped.spans)
    return mapped


def test_the_map_agrees_with_normalise_on_random_text() -> None:
    rng = random.Random(7)
    for _ in range(3000):
        _check(_random_text(rng))


def test_a_gendered_slash_form_maps_both_words_to_the_whole_form() -> None:
    text = "דרוש מפתח/ת backend"
    mapped = _check(text)
    first = mapped.text.index("מפתח")
    a, b = original_range(mapped, first, first + len("מפתח מפתחת"))
    assert text[a:b] == "מפתח/ת"


def test_a_ligature_maps_both_letters_to_the_one_character() -> None:
    mapped = _check("a\ufb01b")
    assert mapped.text == "afib"
    assert mapped.spans[1] == mapped.spans[2] == (1, 2)


def test_niqqud_between_two_mapped_characters_falls_inside_the_range() -> None:
    text = "ש\u05b8לום"
    mapped = _check(text)
    assert original_range(mapped, 0, 2) == (0, 3)


@pytest.mark.parametrize(("start", "end"), [(0, 0), (3, 2), (-1, 2), (0, 99)])
def test_original_range_rejects_a_bad_span(start: int, end: int) -> None:
    with pytest.raises(ValueError, match="span"):
        original_range(normalise_with_map("abc"), start, end)


def test_empty_text_has_no_spans() -> None:
    assert normalise_with_map("") == MappedText("", ())


def test_every_evidence_range_covers_its_text() -> None:
    title = "מפתח/ת Backend Developer"
    body = "We need 2+ years of experience.\r\nJunior  welcome. סטודנט/ית"
    facts = run_chain(PostingForClassify(title, body), [RulesStage()])
    assert facts.evidence
    for item in facts.evidence:
        original = title if item.field == "title" else body
        mapped = normalise_with_map(original)
        a, b = original_range(mapped, item.start, item.end)
        assert item.text in normalise(original[a:b])

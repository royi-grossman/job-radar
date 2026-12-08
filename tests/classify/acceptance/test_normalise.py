# ruff: noqa: RUF001
"""Text normalisation for Hebrew and English posting text."""

import pytest

from job_radar.classify.api import PostingForClassify, normalise, normalise_posting

from .support import EXAMPLE_POSTINGS

ALL_TEXTS: tuple[str, ...] = (
    *(text for pair in EXAMPLE_POSTINGS for text in pair),
    "שָׁלוֹם עוֹלָם",
    "מפתח־תוכנה",
    "מנכ״ל ג׳וניור ‘a’ “b” „c” `d` ´e´",
    "מפתח / ת  ו מפתחים/ות",
    "Frontend/Backend פרונט/בק",
    "  a \t\t b  \n\n  c\t \n",
    "a\x00b",
    "",
    "ｆｕｌｌ\u00a0ｗｉｄｔｈ ① ﬁ",
    "בוגר/ת מנהל/ה סטודנט/ית",
    "a\r\nb\rc \u200fd\ufeff",
)


def test_nfkc_is_applied() -> None:
    assert normalise("ﬁnd Ｐｙｔｈｏｎ") == "find Python"
    assert normalise("a\u00a0b") == "a b"


def test_niqqud_and_cantillation_are_removed() -> None:
    assert normalise("שָׁלוֹם") == "שלום"
    assert normalise("בְּרֵאשִׁ֖ית") == "בראשית"


def test_maqaf_becomes_hyphen() -> None:
    assert normalise("מפתח\u05beתוכנה") == "מפתח-תוכנה"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ג\u05f3וניור", "ג'וניור"),
        ("it\u2019s", "it's"),
        ("\u2018x", "'x"),
        ("a`b", "a'b"),
        ("a\u00b4b", "a'b"),
        ("מנכ\u05f4ל", 'מנכ"ל'),
        ("\u201cquote\u201d", '"quote"'),
        ("\u201equote", '"quote'),
    ],
)
def test_quotes_and_geresh_are_unified(raw: str, expected: str) -> None:
    assert normalise(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("מפתח/ת", "מפתח מפתחת"),
        ("בוגר/ת", "בוגר בוגרת"),
        ("מנהל/ה", "מנהל מנהלה"),
        ("סטודנט/ית", "סטודנט סטודנטית"),
        ("מפתחים/ות", "מפתחים מפתחות"),
        ("מפתח / ת", "מפתח מפתחת"),
        ("מפתח/ת Full Stack", "מפתח מפתחת Full Stack"),
        ("דרוש/ה מפתח/ת", "דרוש דרושה מפתח מפתחת"),
    ],
)
def test_gendered_slash_forms_are_expanded(raw: str, expected: str) -> None:
    assert normalise(raw) == expected


@pytest.mark.parametrize("text", ["Frontend/Backend", "פרונט/בק", "פרונט/בקאנד", "client/server"])
def test_slash_between_full_words_is_left_alone(text: str) -> None:
    assert normalise(text) == text


def test_spaces_and_tabs_collapse_and_lines_are_kept_and_stripped() -> None:
    assert normalise("a   b \n\t c\t d  ") == "a b\nc d"
    assert normalise("  one  \ntwo") == "one\ntwo"


@pytest.mark.parametrize(
    "mark",
    [
        "\u200b",
        "\u200c",
        "\u200d",
        "\u200e",
        "\u200f",
        "\u202a",
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",
        "\u2066",
        "\u2067",
        "\u2068",
        "\u2069",
        "\ufeff",
    ],
)
def test_bidi_and_zero_width_marks_are_removed(mark: str) -> None:
    assert normalise(f"מפתח{mark} Backend") == "מפתח Backend"
    assert normalise(f"Back{mark}end") == "Backend"


def test_crlf_and_cr_become_lf() -> None:
    assert normalise("a\r\nb\rc\nd") == "a\nb\nc\nd"


def test_case_is_kept() -> None:
    assert normalise("Senior BACKEND Engineer") == "Senior BACKEND Engineer"


def test_empty_input_and_nul() -> None:
    assert normalise("") == ""
    assert normalise("a\x00b") == "ab"
    assert "\x00" not in normalise("\x00\x00")


@pytest.mark.parametrize("text", ALL_TEXTS)
def test_normalise_is_idempotent(text: str) -> None:
    once = normalise(text)
    assert normalise(once) == once


def test_normalise_posting_normalises_title_and_body() -> None:
    result = normalise_posting(PostingForClassify(title="מפתח/ת  Go", body_text="a \t b\x00"))
    assert result.title == "מפתח מפתחת Go"
    assert result.body_text == "a b"

# ruff: noqa: RUF001
import pytest

from job_radar.classify.api import PostingForClassify, normalise, normalise_posting


def test_empty_and_nul() -> None:
    assert normalise("") == ""
    assert normalise("a\x00b") == "ab"


def test_nfkc_folds_compatibility_forms() -> None:
    assert normalise("\ufb01x\u00a0it") == "fix it"


def test_niqqud_and_cantillation_removed() -> None:
    assert normalise("מְפַתֵּחַ") == "מפתח"
    assert normalise("בְּרֵאשִׁית\u0591") == "בראשית"


def test_maqaf_becomes_hyphen() -> None:
    assert normalise("פול\u05beסטאק") == "פול-סטאק"


def test_geresh_and_gershayim_become_ascii() -> None:
    assert normalise("ג\u05f3וניור") == "ג'וניור"
    assert normalise("\u2019a\u2018 `b` \u00b4c") == "'a' 'b' 'c"
    assert normalise("\u05f4x\u05f4 \u201cy\u201d \u201ez\u201d") == '"x" "y" "z"'


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("מפתח/ת", "מפתח מפתחת"),
        ("בוגר/ת", "בוגר בוגרת"),
        ("מנהל/ה", "מנהל מנהלה"),
        ("סטודנט/ית", "סטודנט סטודנטית"),
        ("מפתחים/ות", "מפתחים מפתחות"),
        ("מפתח / ת", "מפתח מפתחת"),
        ("מתכנת/ת Python", "מתכנת מתכנתת Python"),
    ],
)
def test_gendered_slash_forms_expand(raw: str, expected: str) -> None:
    assert normalise(raw) == expected


@pytest.mark.parametrize("raw", ["Frontend/Backend", "פרונט/בק", "מפתח/תוכנה", "UI/UX"])
def test_slash_between_full_words_is_kept(raw: str) -> None:
    assert normalise(raw) == raw


def test_final_letter_becomes_medial_before_suffix() -> None:
    assert normalise("בן/ת") == "בן בנת"


def test_spaces_collapse_and_lines_are_kept_and_stripped() -> None:
    assert normalise("  a \t b  \r\n  c\u2028d \n\n e") == "a b\nc\nd\n\ne"


def test_case_is_kept() -> None:
    assert normalise("Senior QA") == "Senior QA"


def test_bidi_marks_removed() -> None:
    assert normalise("\u200fמפתח\u200e") == "מפתח"


@pytest.mark.parametrize(
    "raw",
    [
        "מפתח/ת Full Stack\n\n  עד שנתיים ניסיון  ",
        "a\n\n",
        "מְפַתֵּחַ\u05beבכיר ג\u05f3וניור",
        "x\u00a0\u00a0y\t\tz\r\n",
        "מפתחים/ות / ת",
        "",
    ],
)
def test_idempotent(raw: str) -> None:
    once = normalise(raw)
    assert normalise(once) == once


def test_normalise_posting_normalises_both_fields() -> None:
    result = normalise_posting(PostingForClassify(title=" מפתח/ת ", body_text="a  b"))
    assert result.title == "מפתח מפתחת"
    assert result.body_text == "a b"


def test_zero_width_and_bidi_marks_are_removed_and_crlf_becomes_lf() -> None:
    assert normalise("a\u200bb\u200c\u200dc\u2066d\u2069\ufeffe") == "abcde"
    assert normalise("x\r\ny\rz") == "x\ny\nz"

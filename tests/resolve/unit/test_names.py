import pytest

from job_radar.resolve.api import (
    MatchOutcome,
    MatchThresholds,
    best_match,
    match_names,
    normalise_company_name,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Acme Ltd", "acme"),
        ("ACME Ltd.", "acme"),
        ("Acme, Inc.", "acme"),
        ("Acme Holdings Co Ltd", "acme holdings"),
        ("Acme (Israel)", "acme"),
        ("Acme Israel", "acme"),
        ("Israel", "israel"),
        ("Acme-Labs", "acme labs"),
        ('אקמי בע"מ', "אקמי"),
        ("אקמי בעמ", "אקמי"),
        ("אקמי בע''מ", "אקמי"),
        ("אקמי בע\u05f4מ", "אקמי"),
        ("אקמי בע\u201dמ", "אקמי"),
        ("Ltd", "ltd"),
        ('שָׁלוֹם בע"מ', "שלום"),
        ("C++ Inc", "c++"),
        ("C# Labs", "c# labs"),
        ("Acme + Labs", "acme labs"),
        ('בע"מ', "בעמ"),
        ("בע''מ", "בעמ"),
        ("Inc.", "inc"),
        ("Ltd Inc", "ltd"),
        ("Acme Ltd,", "acme"),
        ("Acme Co., Ltd.", "acme"),
        ("  Acme   Labs  ", "acme labs"),
    ],
)
def test_normalise(raw: str, expected: str) -> None:
    assert normalise_company_name(raw) == expected


def test_suffix_only_inside_a_word_is_kept() -> None:
    assert normalise_company_name("Incognito") == "incognito"
    assert normalise_company_name("Acme Coltd") == "acme coltd"


def test_same_company_with_suffix_is_accepted() -> None:
    match = match_names("Acme Ltd", "ACME")
    assert match.score == 100
    assert match.outcome is MatchOutcome.ACCEPT


def test_extra_word_is_accepted_by_token_set() -> None:
    assert match_names("Acme Technologies Ltd", "Acme").outcome is MatchOutcome.ACCEPT


def test_unrelated_names_are_rejected() -> None:
    assert match_names("Acme", "Zebra Labs").outcome is MatchOutcome.REJECT


def test_hebrew_suffix_is_ignored() -> None:
    assert match_names('אקמי בע"מ', "אקמי").outcome is MatchOutcome.ACCEPT


def test_empty_name_is_rejected_with_zero() -> None:
    match = match_names(" , ", "Acme")
    assert (match.score, match.outcome) == (0, MatchOutcome.REJECT)
    assert match_names("", "").outcome is MatchOutcome.REJECT


def test_thresholds_are_inclusive() -> None:
    t = MatchThresholds(accept_at=100, review_at=100 - 1e-9)
    assert match_names("acme", "acme", t).outcome is MatchOutcome.ACCEPT
    t = MatchThresholds(accept_at=100, review_at=50)
    assert match_names("acme", "acmf", t).outcome is MatchOutcome.REVIEW


def test_boundaries_follow_score() -> None:
    score = match_names("abcdefghij", "abcdefghix").score
    assert 0 < score < 99
    accept = MatchThresholds(accept_at=score, review_at=score - 1)
    assert match_names("abcdefghij", "abcdefghix", accept).outcome is MatchOutcome.ACCEPT
    review = MatchThresholds(accept_at=score + 1, review_at=score)
    assert match_names("abcdefghij", "abcdefghix", review).outcome is MatchOutcome.REVIEW
    reject = MatchThresholds(accept_at=100, review_at=score + 1)
    assert match_names("abcdefghij", "abcdefghix", reject).outcome is MatchOutcome.REJECT


@pytest.mark.parametrize(("accept", "review"), [(50, 50), (50, 60), (101, 10), (90, -1)])
def test_bad_thresholds_are_refused(accept: float, review: float) -> None:
    with pytest.raises(ValueError, match="thresholds"):
        MatchThresholds(accept_at=accept, review_at=review)


def test_best_match_takes_the_highest_score() -> None:
    match = best_match("Acme Ltd", ["Zebra", "Acme", "Acme Labs"])
    assert match.score == 100
    assert match.b_normalised == "acme"


def test_best_match_without_usable_names_is_rejected() -> None:
    for names in ([], ["", " , "]):
        match = best_match("Acme", names)
        assert (match.score, match.outcome) == (0, MatchOutcome.REJECT)

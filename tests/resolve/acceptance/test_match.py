"""Fuzzy name matching: examples, exact score boundaries, thresholds, best match."""

import dataclasses
from collections.abc import Iterator

import pytest
from rapidfuzz import fuzz

from job_radar.resolve.api import (
    MatchOutcome,
    MatchThresholds,
    NameMatch,
    best_match,
    match_names,
    normalise_company_name,
)

# Same length, so each substitution costs two edits: the score is exact.
SCORE_90 = ("abcdefghij", "abcdefghik")  # 90.0
SCORE_60 = ("abcdefghij", "abcdefwxyz")  # 60.0
SCORE_JUST_BELOW_90 = ("abcdefghi", "abcdefghk")  # 88.9
SCORE_JUST_BELOW_60 = ("abcdefghijkl", "abcdefgwxyzq")  # 58.3


def test_same_name_with_legal_suffix_scores_100() -> None:
    result = match_names("Acme Ltd", "ACME")

    assert result.score == 100
    assert result.outcome is MatchOutcome.ACCEPT
    assert result.a_normalised == "acme"
    assert result.b_normalised == "acme"


def test_extra_words_on_one_side_still_accept() -> None:
    result = match_names("Acme Technologies Ltd", "Acme")

    assert result.outcome is MatchOutcome.ACCEPT
    assert result.a_normalised == "acme technologies"


def test_different_names_are_rejected() -> None:
    result = match_names("Acme", "Zebra Labs")

    assert result.outcome is MatchOutcome.REJECT
    assert result.score < 60


def test_hebrew_name_with_and_without_suffix_accepts() -> None:
    result = match_names('אקמי בע"מ', "אקמי")

    assert result.outcome is MatchOutcome.ACCEPT
    assert result.score == 100


def test_hebrew_and_latin_spellings_of_one_name_do_not_match() -> None:
    assert match_names("אקמי", "Acme").outcome is MatchOutcome.REJECT


def test_score_is_the_token_set_ratio_of_the_normalised_names() -> None:
    a, b = "Acme Data Systems Inc.", "Systems Data Zebra Ltd"

    result = match_names(a, b)

    expected = fuzz.token_set_ratio(normalise_company_name(a), normalise_company_name(b))
    assert result.score == pytest.approx(expected)
    assert isinstance(result, NameMatch)
    assert isinstance(result.score, float)


def test_word_order_does_not_matter() -> None:
    assert match_names("Labs Acme", "Acme Labs").score == 100


def test_score_is_the_same_both_ways() -> None:
    forward = match_names("Acme Robotics", "Acme Roboticz Ltd")
    backward = match_names("Acme Roboticz Ltd", "Acme Robotics")

    assert forward.score == pytest.approx(backward.score)
    assert forward.outcome is backward.outcome


def test_same_inputs_give_equal_results() -> None:
    assert match_names("Acme Ltd", "Acme Labs") == match_names("Acme Ltd", "Acme Labs")


# ------------------------------------------------------------------ boundaries


def test_the_test_pairs_really_have_the_scores_they_claim() -> None:
    assert fuzz.token_set_ratio(*SCORE_90) == 90.0
    assert fuzz.token_set_ratio(*SCORE_60) == 60.0
    assert 60 < fuzz.token_set_ratio(*SCORE_JUST_BELOW_90) < 90
    assert fuzz.token_set_ratio(*SCORE_JUST_BELOW_60) < 60


def test_exactly_90_is_accept() -> None:
    assert match_names(*SCORE_90).outcome is MatchOutcome.ACCEPT


def test_just_below_90_is_review() -> None:
    assert match_names(*SCORE_JUST_BELOW_90).outcome is MatchOutcome.REVIEW


def test_exactly_60_is_review() -> None:
    assert match_names(*SCORE_60).outcome is MatchOutcome.REVIEW


def test_just_below_60_is_reject() -> None:
    result = match_names(*SCORE_JUST_BELOW_60)

    assert result.outcome is MatchOutcome.REJECT
    assert result.score > 0


def test_custom_thresholds_are_inclusive_at_the_score() -> None:
    score = match_names("abcd", "abce").score
    assert 0 < score < 100

    assert match_names("abcd", "abce", MatchThresholds(score, 0)).outcome is MatchOutcome.ACCEPT
    above = MatchThresholds(score + 0.01, 0)
    assert match_names("abcd", "abce", above).outcome is MatchOutcome.REVIEW
    assert match_names("abcd", "abce", MatchThresholds(100, score)).outcome is MatchOutcome.REVIEW
    below = MatchThresholds(100, score + 0.01)
    assert match_names("abcd", "abce", below).outcome is MatchOutcome.REJECT


def test_accept_at_100_accepts_only_identical_normalised_names() -> None:
    t = MatchThresholds(accept_at=100, review_at=0)

    assert match_names("Acme Ltd", "acme", t).outcome is MatchOutcome.ACCEPT
    assert match_names("Acme", "Acme Labs", t).outcome is MatchOutcome.ACCEPT  # token set
    assert match_names("Acme", "Acmee", t).outcome is MatchOutcome.REVIEW


def test_review_at_zero_never_rejects_a_real_name() -> None:
    t = MatchThresholds(accept_at=90, review_at=0)

    assert match_names("Acme", "Zebra Labs", t).outcome is MatchOutcome.REVIEW


def test_default_thresholds_are_90_and_60() -> None:
    t = MatchThresholds()

    assert (t.accept_at, t.review_at) == (90, 60)


@pytest.mark.parametrize(
    ("accept_at", "review_at"),
    [(60, 60), (50, 60), (90, -1), (101, 60), (100, 100), (0, 0)],
)
def test_invalid_thresholds_are_refused(accept_at: float, review_at: float) -> None:
    with pytest.raises(ValueError):
        MatchThresholds(accept_at=accept_at, review_at=review_at)


def test_thresholds_are_immutable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        MatchThresholds().accept_at = 10  # type: ignore[misc]


# ------------------------------------------------------------------ empty names


@pytest.mark.parametrize(
    ("a", "b"),
    [("", "Acme"), ("Acme", ""), ("", ""), ("   ", "Acme"), ("!!!", "Acme"), ("Acme", "...")],
)
def test_a_name_that_is_empty_after_normalising_is_rejected_with_score_zero(a: str, b: str) -> None:
    result = match_names(a, b)

    assert result.score == 0
    assert result.outcome is MatchOutcome.REJECT


def test_empty_names_are_rejected_even_with_permissive_thresholds() -> None:
    result = match_names("", "", MatchThresholds(accept_at=1, review_at=0))

    assert result.score == 0
    assert result.outcome is MatchOutcome.REJECT


# ------------------------------------------------------------------ best match


def test_best_match_takes_the_highest_score() -> None:
    result = best_match("Acme Ltd", ["Zebra Labs", "Acme", "Acme Robotics"])

    assert result.score == 100
    assert result.outcome is MatchOutcome.ACCEPT
    assert result.a_normalised == "acme"
    assert result.b_normalised in {"acme", "acme robotics"}


def test_best_match_agrees_with_match_names_for_a_single_name() -> None:
    assert best_match("Acme Ltd", ["Acmee"]) == match_names("Acme Ltd", "Acmee")


def test_best_match_is_independent_of_the_order_of_names() -> None:
    names = ["Zebra Labs", "Acmee Inc", "Acme Robotics Ltd"]

    forward = best_match("Acme", names)
    backward = best_match("Acme", list(reversed(names)))

    assert forward.score == pytest.approx(backward.score)
    assert forward.outcome is backward.outcome


def test_best_match_accepts_a_one_shot_iterator() -> None:
    def names() -> Iterator[str]:
        yield "Zebra"
        yield "Acme"

    assert best_match("Acme Ltd", names()).outcome is MatchOutcome.ACCEPT


def test_best_match_skips_blank_names() -> None:
    result = best_match("Acme", ["", "  ", "!!!", "Acme Inc"])

    assert result.outcome is MatchOutcome.ACCEPT


@pytest.mark.parametrize("names", [[], [""], ["   ", "!!!", "..."]])
def test_best_match_without_usable_names_is_reject_with_score_zero(names: list[str]) -> None:
    result = best_match("Acme", names)

    assert result.score == 0
    assert result.outcome is MatchOutcome.REJECT


def test_best_match_of_an_empty_candidate_is_reject_with_score_zero() -> None:
    result = best_match("", ["Acme"])

    assert result.score == 0
    assert result.outcome is MatchOutcome.REJECT


def test_best_match_uses_the_given_thresholds() -> None:
    names = [SCORE_90[1]]

    assert best_match(SCORE_90[0], names).outcome is MatchOutcome.ACCEPT
    assert best_match(SCORE_90[0], names, MatchThresholds(95, 60)).outcome is MatchOutcome.REVIEW

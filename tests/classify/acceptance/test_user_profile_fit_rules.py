"""The fit rule under different user profiles, and how a profile is read from a mapping."""

import dataclasses
from collections.abc import Mapping

import pytest

from job_radar.classify.api import (
    DEFAULT_PROFILE,
    Facts,
    Method,
    Profile,
    RoleFamily,
    Seniority,
    Verdict,
    fit,
)

F = RoleFamily
S = Seniority
V = Verdict

FAMILIES = DEFAULT_PROFILE.target_families


def facts(family: RoleFamily, years: int | None, seniority: Seniority) -> Facts:
    return Facts(family, years, seniority, Method.RULES, (), "rules-1")


SENIOR_ONLY = Profile(FAMILIES, frozenset({S.SENIOR}), 0, None)
MID_SENIOR = Profile(FAMILIES, frozenset({S.MID, S.SENIOR}), 0, None)
NO_MAX = Profile(FAMILIES, frozenset({S.ENTRY}), 0, None)
MIN_YEARS = Profile(FAMILIES, frozenset({S.MID, S.SENIOR}), 3, 8)

PROFILES = {
    "default": DEFAULT_PROFILE,
    "senior only": SENIOR_ONLY,
    "mid and senior": MID_SENIOR,
    "no max": NO_MAX,
    "min years": MIN_YEARS,
}


def reference(given: Facts, profile: Profile) -> Verdict:
    """The rule order, written out independently."""
    years = given.min_years
    if given.seniority is not S.UNKNOWN and given.seniority not in profile.seniority:
        return V.UNFIT
    if years is not None and profile.max_years is not None and years > profile.max_years:
        return V.UNFIT
    if years is not None and years < profile.min_years:
        return V.UNFIT
    if given.role_family is F.UNKNOWN:
        return V.UNKNOWN
    if given.role_family not in profile.target_families:
        return V.UNFIT
    if years is not None or given.seniority is not S.UNKNOWN:
        return V.FIT
    return V.UNKNOWN


def test_the_default_profile_is_todays_behaviour() -> None:
    assert DEFAULT_PROFILE.seniority == frozenset({S.ENTRY})
    assert DEFAULT_PROFILE.min_years == 0
    assert DEFAULT_PROFILE.max_years == 2
    assert DEFAULT_PROFILE.target_families == frozenset(
        {F.BACKEND, F.FRONTEND, F.FULL_STACK, F.SOFTWARE_ENGINEER, F.GENERIC}
    )


def test_profile_fields_come_in_the_documented_order_and_are_frozen() -> None:
    names = [f.name for f in dataclasses.fields(Profile)]
    assert names == ["target_families", "seniority", "min_years", "max_years"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_PROFILE.min_years = 1  # type: ignore[misc]
    assert not hasattr(DEFAULT_PROFILE, "__dict__")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (facts(F.BACKEND, None, S.SENIOR), V.FIT),
        (facts(F.BACKEND, 10, S.SENIOR), V.FIT),
        (facts(F.BACKEND, 0, S.ENTRY), V.UNFIT),
        (facts(F.BACKEND, None, S.MID), V.UNFIT),
        (facts(F.BACKEND, None, S.UNKNOWN), V.UNKNOWN),
        (facts(F.BACKEND, 2, S.UNKNOWN), V.FIT),
        (facts(F.UNKNOWN, None, S.SENIOR), V.UNKNOWN),
        (facts(F.UNKNOWN, None, S.ENTRY), V.UNFIT),
        (facts(F.UNKNOWN, None, S.UNKNOWN), V.UNKNOWN),
        (facts(F.QA, None, S.SENIOR), V.UNFIT),
        (facts(F.OTHER, 12, S.SENIOR), V.UNFIT),
    ],
)
def test_senior_only_profile(given: Facts, expected: Verdict) -> None:
    assert fit(given, SENIOR_ONLY) is expected


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (facts(F.BACKEND, None, S.MID), V.FIT),
        (facts(F.FULL_STACK, 4, S.MID), V.FIT),
        (facts(F.BACKEND, None, S.SENIOR), V.FIT),
        (facts(F.BACKEND, None, S.ENTRY), V.UNFIT),
        (facts(F.BACKEND, 1, S.ENTRY), V.UNFIT),
        (facts(F.BACKEND, None, S.UNKNOWN), V.UNKNOWN),
        (facts(F.UNKNOWN, None, S.MID), V.UNKNOWN),
        (facts(F.QA, None, S.MID), V.UNFIT),
    ],
)
def test_mid_and_senior_profile(given: Facts, expected: Verdict) -> None:
    assert fit(given, MID_SENIOR) is expected


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (facts(F.BACKEND, 30, S.ENTRY), V.FIT),
        (facts(F.BACKEND, 30, S.UNKNOWN), V.FIT),
        (facts(F.BACKEND, 30, S.SENIOR), V.UNFIT),
        (facts(F.BACKEND, None, S.UNKNOWN), V.UNKNOWN),
        (facts(F.UNKNOWN, 30, S.UNKNOWN), V.UNKNOWN),
    ],
)
def test_profile_without_a_maximum(given: Facts, expected: Verdict) -> None:
    assert fit(given, NO_MAX) is expected


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (facts(F.BACKEND, 2, S.MID), V.UNFIT),
        (facts(F.BACKEND, 3, S.MID), V.FIT),
        (facts(F.BACKEND, 8, S.SENIOR), V.FIT),
        (facts(F.BACKEND, 9, S.SENIOR), V.UNFIT),
        (facts(F.BACKEND, None, S.MID), V.FIT),
        (facts(F.BACKEND, 0, S.UNKNOWN), V.UNFIT),
        (facts(F.BACKEND, 3, S.UNKNOWN), V.FIT),
        (facts(F.BACKEND, None, S.UNKNOWN), V.UNKNOWN),
        (facts(F.UNKNOWN, 2, S.UNKNOWN), V.UNFIT),
        (facts(F.UNKNOWN, 4, S.UNKNOWN), V.UNKNOWN),
        (facts(F.QA, 4, S.UNKNOWN), V.UNFIT),
        (facts(F.BACKEND, 5, S.ENTRY), V.UNFIT),
    ],
)
def test_profile_with_a_minimum_and_a_maximum(given: Facts, expected: Verdict) -> None:
    assert fit(given, MIN_YEARS) is expected


@pytest.mark.parametrize("name", list(PROFILES))
def test_every_combination_follows_the_rule_order(name: str) -> None:
    profile = PROFILES[name]
    wrong = []
    for family in RoleFamily:
        for seniority in Seniority:
            for years in [None, *range(12)]:
                given = facts(family, years, seniority)
                if fit(given, profile) is not reference(given, profile):
                    wrong.append((family, seniority, years))
    assert wrong == []


def test_the_default_profile_keeps_the_verdicts_of_before() -> None:
    for family in RoleFamily:
        for seniority in Seniority:
            for years in [None, *range(8)]:
                given = facts(family, years, seniority)
                if seniority in (S.MID, S.SENIOR) or (years is not None and years > 2):
                    assert fit(given, DEFAULT_PROFILE) is V.UNFIT
                elif family is F.UNKNOWN:
                    assert fit(given, DEFAULT_PROFILE) is V.UNKNOWN
                elif family not in DEFAULT_PROFILE.target_families:
                    assert fit(given, DEFAULT_PROFILE) is V.UNFIT
                elif years is not None or seniority is S.ENTRY:
                    assert fit(given, DEFAULT_PROFILE) is V.FIT
                else:
                    assert fit(given, DEFAULT_PROFILE) is V.UNKNOWN


def test_a_profile_accepting_senior_makes_a_senior_posting_fit() -> None:
    assert fit(facts(F.BACKEND, 0, S.SENIOR), SENIOR_ONLY) is V.FIT
    assert fit(facts(F.BACKEND, 0, S.SENIOR), DEFAULT_PROFILE) is V.UNFIT


def test_from_mapping_reads_the_new_keys() -> None:
    profile = Profile.from_mapping({"seniority": ["Senior", "mid"], "min_years": 3, "max_years": 9})
    assert profile.seniority == frozenset({S.SENIOR, S.MID})
    assert profile.min_years == 3
    assert profile.max_years == 9
    assert profile.target_families == DEFAULT_PROFILE.target_families


def test_from_mapping_accepts_no_maximum_and_missing_keys() -> None:
    assert Profile.from_mapping({"max_years": None}).max_years is None
    assert Profile.from_mapping({"seniority": ["senior"]}).max_years == DEFAULT_PROFILE.max_years
    assert Profile.from_mapping({"min_years": 0}).min_years == 0
    assert Profile.from_mapping({"min_years": 2}).min_years == 2  # equal to the default maximum
    assert Profile.from_mapping({}) == DEFAULT_PROFILE


@pytest.mark.parametrize(
    ("data", "word"),
    [
        ({"colour": "red"}, "unknown profile keys"),
        ({"target_families": []}, "must not be empty"),
        ({"target_families": ["chef"]}, "unknown role family"),
        ({"seniority": []}, "seniority must not be empty"),
        ({"seniority": ["unknown"]}, "not a valid seniority"),
        ({"seniority": ["UNKNOWN"]}, "not a valid seniority"),
        ({"seniority": ["senior", "wizard"]}, "unknown seniority"),
        ({"seniority": "senior"}, "seniority"),
        ({"seniority": None}, "seniority"),
        ({"seniority": [3]}, "seniority"),
        ({"min_years": -1}, "min_years must be a non-negative integer"),
        ({"min_years": "1"}, "min_years must be a non-negative integer"),
        ({"min_years": 1.5}, "min_years must be a non-negative integer"),
        ({"min_years": True}, "min_years must be a non-negative integer"),
        ({"min_years": None}, "min_years must be a non-negative integer"),
        ({"max_years": -1}, "max_years must be a non-negative integer or null"),
        ({"max_years": "2"}, "max_years must be a non-negative integer or null"),
        ({"max_years": 2.0}, "max_years must be a non-negative integer or null"),
        ({"max_years": False}, "max_years must be a non-negative integer or null"),
        ({"min_years": 5, "max_years": 4}, "max_years must not be below min_years"),
        ({"min_years": 3}, "max_years must not be below min_years"),
    ],
)
def test_from_mapping_rejects_bad_input_with_a_clear_message(
    data: Mapping[str, object], word: str
) -> None:
    with pytest.raises(ValueError, match=word):
        Profile.from_mapping(data)

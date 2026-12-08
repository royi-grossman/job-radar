"""Fit verdicts derived from facts and a profile, and profile parsing."""

from collections.abc import Mapping

import pytest

from job_radar.classify.api import (
    DEFAULT_PROFILE,
    Facts,
    Method,
    PostingForClassify,
    Profile,
    RoleFamily,
    RulesStage,
    Seniority,
    Verdict,
    fit,
    run_chain,
)

F = RoleFamily
S = Seniority
V = Verdict


def facts(family: RoleFamily, years: int | None, seniority: Seniority) -> Facts:
    return Facts(family, years, seniority, Method.RULES, (), "rules-1")


def classify(title: str, body: str = "", profile: Profile = DEFAULT_PROFILE) -> Verdict:
    result = run_chain(PostingForClassify(title=title, body_text=body), [RulesStage()])
    return fit(result, profile)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (facts(F.BACKEND, 0, S.SENIOR), V.UNFIT),
        (facts(F.BACKEND, None, S.MID), V.UNFIT),
        (facts(F.UNKNOWN, None, S.SENIOR), V.UNFIT),
        (facts(F.BACKEND, 3, S.ENTRY), V.UNFIT),
        (facts(F.UNKNOWN, 5, S.UNKNOWN), V.UNFIT),
        (facts(F.QA, None, S.ENTRY), V.UNFIT),
        (facts(F.QA, 1, S.UNKNOWN), V.UNFIT),
        (facts(F.OTHER, None, S.ENTRY), V.UNFIT),
        (facts(F.OTHER, None, S.UNKNOWN), V.UNFIT),
        (facts(F.UNKNOWN, None, S.UNKNOWN), V.UNKNOWN),
        (facts(F.UNKNOWN, 1, S.ENTRY), V.UNKNOWN),
        (facts(F.BACKEND, 2, S.UNKNOWN), V.FIT),
        (facts(F.BACKEND, 0, S.UNKNOWN), V.FIT),
        (facts(F.GENERIC, 1, S.UNKNOWN), V.FIT),
        (facts(F.SOFTWARE_ENGINEER, None, S.ENTRY), V.FIT),
        (facts(F.FRONTEND, None, S.ENTRY), V.FIT),
        (facts(F.FULL_STACK, 2, S.ENTRY), V.FIT),
        (facts(F.BACKEND, None, S.UNKNOWN), V.UNKNOWN),
    ],
)
def test_default_profile_verdicts(given: Facts, expected: Verdict) -> None:
    assert fit(given, DEFAULT_PROFILE) is expected


def test_changing_the_profile_changes_the_verdict_without_reclassifying() -> None:
    given = facts(F.QA, None, S.ENTRY)
    assert fit(given, DEFAULT_PROFILE) is V.UNFIT
    assert fit(given, Profile.from_mapping({"target_families": ["qa"]})) is V.FIT
    assert fit(given, Profile.from_mapping({"target_families": ["qa", "backend"]})) is V.FIT


def test_max_years_is_inclusive_and_configurable() -> None:
    profile = Profile(target_families=frozenset({F.BACKEND}), max_years=5)
    assert fit(facts(F.BACKEND, 5, S.UNKNOWN), profile) is V.FIT
    assert fit(facts(F.BACKEND, 6, S.UNKNOWN), profile) is V.UNFIT
    assert fit(facts(F.BACKEND, 3, S.UNKNOWN), DEFAULT_PROFILE) is V.UNFIT


def test_other_can_be_a_target() -> None:
    profile = Profile(target_families=frozenset({F.OTHER}), max_years=2)
    assert fit(facts(F.OTHER, None, S.ENTRY), profile) is V.FIT


def test_senior_stays_unfit_under_any_profile() -> None:
    profile = Profile(target_families=frozenset(F) - {F.UNKNOWN}, max_years=15)
    assert fit(facts(F.BACKEND, 0, S.SENIOR), profile) is V.UNFIT


@pytest.mark.parametrize(
    ("title", "body", "expected"),
    [
        ("Senior Backend Engineer", "You will mentor junior developers.", V.UNFIT),
        ("Software Engineer", "0-2 years of experience", V.FIT),
        ("R&D Engineer", "", V.UNKNOWN),
        ("מפתח/ת Full Stack", "עד שנתיים ניסיון", V.FIT),
        (
            "Backend Developer",
            "3+ years of experience in Python. Experience with Go - an advantage",
            V.UNFIT,
        ),
        ("QA Engineer", "junior position", V.UNFIT),
        ("Junior Data Engineer", "", V.UNFIT),
        ("Sales Manager", "", V.UNFIT),
        ("Backend Developer", "", V.UNKNOWN),
    ],
)
def test_end_to_end_verdicts_under_default_profile(
    title: str, body: str, expected: Verdict
) -> None:
    assert classify(title, body) is expected


def test_end_to_end_facts_for_the_documented_examples() -> None:
    stage = RulesStage()
    senior = run_chain(
        PostingForClassify("Senior Backend Engineer", "You will mentor junior developers."),
        [stage],
    )
    assert (senior.role_family, senior.seniority) == (F.BACKEND, S.SENIOR)

    zero = run_chain(PostingForClassify("Software Engineer", "0-2 years of experience"), [stage])
    assert (zero.role_family, zero.min_years) == (F.SOFTWARE_ENGINEER, 0)

    generic = run_chain(PostingForClassify("R&D Engineer", ""), [stage])
    assert generic.role_family is F.GENERIC

    hebrew = run_chain(PostingForClassify("מפתח/ת Full Stack", "עד שנתיים ניסיון"), [stage])
    assert (hebrew.role_family, hebrew.min_years) == (F.FULL_STACK, 0)

    backend = run_chain(
        PostingForClassify(
            "Backend Developer",
            "3+ years of experience in Python. Experience with Go - an advantage",
        ),
        [stage],
    )
    assert backend.min_years == 3

    sales = run_chain(PostingForClassify("Sales Manager", ""), [stage])
    assert (sales.role_family, sales.seniority) == (F.OTHER, S.SENIOR)

    undecided = run_chain(PostingForClassify("Backend Developer", ""), [stage])
    assert undecided.method is Method.NONE


def test_junior_data_engineer_is_fit_only_for_a_profile_targeting_data() -> None:
    result = run_chain(PostingForClassify("Junior Data Engineer", ""), [RulesStage()])
    assert (result.role_family, result.seniority) == (F.DATA, S.ENTRY)
    assert fit(result, DEFAULT_PROFILE) is V.UNFIT
    assert fit(result, Profile.from_mapping({"target_families": ["data"]})) is V.FIT


def test_qa_engineer_with_junior_position_is_fit_only_for_a_profile_targeting_qa() -> None:
    result = run_chain(PostingForClassify("QA Engineer", "junior position"), [RulesStage()])
    assert (result.role_family, result.seniority) == (F.QA, S.ENTRY)
    assert fit(result, DEFAULT_PROFILE) is V.UNFIT
    assert fit(result, Profile.from_mapping({"target_families": ["qa"]})) is V.FIT


def test_profile_from_mapping_parses_families_case_insensitively() -> None:
    profile = Profile.from_mapping(
        {"target_families": ["full_stack", "Backend", "DATA"], "max_years": 4}
    )
    assert profile.target_families == frozenset({F.FULL_STACK, F.BACKEND, F.DATA})
    assert profile.max_years == 4


def test_profile_from_mapping_takes_defaults_for_missing_keys() -> None:
    assert Profile.from_mapping({}) == DEFAULT_PROFILE
    only_families = Profile.from_mapping({"target_families": ["qa"]})
    assert only_families.max_years == DEFAULT_PROFILE.max_years
    only_years = Profile.from_mapping({"max_years": 0})
    assert only_years.max_years == 0
    assert only_years.target_families == DEFAULT_PROFILE.target_families


@pytest.mark.parametrize(
    "data",
    [
        {"target_families": ["chef"]},
        {"target_families": ["backend", "chef"]},
        {"target_families": []},
        {"target_families": ["unknown"]},
        {"target_families": ["UNKNOWN"]},
        {"target_families": ["backend", "unknown"]},
        {"target_families": [1]},
        {"max_years": -1},
        {"max_years": "2"},
        {"max_years": 2.5},
        {"max_years": 2.0},
        {"max_years": None},
        {"max_years": True},
        {"max_years": False},
    ],
)
def test_profile_from_mapping_rejects_bad_input(data: Mapping[str, object]) -> None:
    with pytest.raises(ValueError):
        Profile.from_mapping(data)

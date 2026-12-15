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


def make_facts(
    family: RoleFamily = RoleFamily.BACKEND,
    years: int | None = None,
    seniority: Seniority = Seniority.UNKNOWN,
) -> Facts:
    return Facts(family, years, seniority, Method.RULES, (), "test")


def test_default_profile_targets_general_software_roles() -> None:
    assert DEFAULT_PROFILE.max_years == 2
    assert RoleFamily.SOFTWARE_ENGINEER in DEFAULT_PROFILE.target_families
    assert RoleFamily.QA not in DEFAULT_PROFILE.target_families


def test_decided_needs_family_and_seniority_or_years() -> None:
    assert not make_facts().decided
    assert make_facts(years=0).decided
    assert make_facts(seniority=Seniority.ENTRY).decided
    assert not make_facts(RoleFamily.UNKNOWN, years=1).decided


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        (make_facts(seniority=Seniority.SENIOR), Verdict.UNFIT),
        (make_facts(seniority=Seniority.MID), Verdict.UNFIT),
        (make_facts(years=3), Verdict.UNFIT),
        (make_facts(years=2), Verdict.FIT),
        (make_facts(years=0), Verdict.FIT),
        (make_facts(RoleFamily.QA, seniority=Seniority.ENTRY), Verdict.UNFIT),
        (make_facts(RoleFamily.OTHER, seniority=Seniority.ENTRY), Verdict.UNFIT),
        (make_facts(RoleFamily.UNKNOWN), Verdict.UNKNOWN),
        (make_facts(seniority=Seniority.ENTRY), Verdict.FIT),
        (make_facts(), Verdict.UNKNOWN),
        (make_facts(RoleFamily.UNKNOWN, seniority=Seniority.SENIOR), Verdict.UNFIT),
    ],
)
def test_fit_default_profile(facts: Facts, expected: Verdict) -> None:
    assert fit(facts, DEFAULT_PROFILE) == expected


def test_fit_follows_the_profile_without_reclassifying() -> None:
    facts = make_facts(RoleFamily.QA, seniority=Seniority.ENTRY)
    qa_profile = Profile(frozenset({RoleFamily.QA}), DEFAULT_PROFILE.seniority, 0, 2)
    assert fit(facts, DEFAULT_PROFILE) == Verdict.UNFIT
    assert fit(facts, qa_profile) == Verdict.FIT
    assert (
        fit(
            make_facts(years=4),
            Profile(DEFAULT_PROFILE.target_families, DEFAULT_PROFILE.seniority, 0, 5),
        )
        == Verdict.FIT
    )


def test_from_mapping_reads_names_case_insensitively() -> None:
    profile = Profile.from_mapping({"target_families": ["Full_Stack", "QA"], "max_years": 1})
    assert profile == Profile(
        frozenset({RoleFamily.FULL_STACK, RoleFamily.QA}), DEFAULT_PROFILE.seniority, 0, 1
    )


def test_from_mapping_missing_keys_use_defaults() -> None:
    assert Profile.from_mapping({}) == DEFAULT_PROFILE
    assert Profile.from_mapping({"max_years": 4}).target_families == (
        DEFAULT_PROFILE.target_families
    )


@pytest.mark.parametrize(
    "data",
    [
        {"target_families": []},
        {"target_families": ["nonsense"]},
        {"target_families": ["unknown"]},
        {"target_families": "backend"},
        {"target_families": [3]},
        {"max_years": -1},
        {"max_years": 1.5},
        {"max_years": "2"},
        {"max_years": True},
    ],
)
def test_from_mapping_rejects_bad_input(data: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        Profile.from_mapping(data)


def test_profile_rejects_unknown_keys() -> None:
    with pytest.raises(ValueError, match="max_year"):
        Profile.from_mapping({"max_year": 1})
    assert Profile.from_mapping({"max_years": 1}).target_families == (
        DEFAULT_PROFILE.target_families
    )


@pytest.mark.parametrize("key", ["min_years", "max_years"])
def test_years_beyond_a_sane_limit_are_rejected(key: str) -> None:
    with pytest.raises(ValueError, match="at most 100"):
        Profile.from_mapping({key: 10**10})

"""Enums, constants and the shape of the public values."""

import dataclasses
from enum import StrEnum

import pytest

from job_radar.classify.api import (
    DEFAULT_PROFILE,
    RULES_VERSION,
    Evidence,
    Facts,
    Field,
    Method,
    NormalisedPosting,
    PostingForClassify,
    RoleFamily,
    RulesStage,
    Seniority,
    Verdict,
)

EXPECTED_FAMILIES = {
    "FULL_STACK",
    "BACKEND",
    "FRONTEND",
    "SOFTWARE_ENGINEER",
    "GENERIC",
    "MOBILE",
    "QA",
    "DEVOPS",
    "ML",
    "DATA",
    "EMBEDDED",
    "SECURITY",
    "PRODUCT",
    "DESIGN",
    "OTHER",
    "UNKNOWN",
}


def test_role_family_has_exactly_the_documented_members_with_snake_case_values() -> None:
    assert {m.name for m in RoleFamily} == EXPECTED_FAMILIES
    for member in RoleFamily:
        assert member.value == member.name.lower()
    assert RoleFamily.FULL_STACK.value == "full_stack"
    assert RoleFamily.SOFTWARE_ENGINEER.value == "software_engineer"


@pytest.mark.parametrize(
    ("enum_type", "names"),
    [
        (Seniority, {"ENTRY", "MID", "SENIOR", "UNKNOWN"}),
        (Method, {"RULES", "LLM", "NONE"}),
        (Verdict, {"FIT", "UNKNOWN", "UNFIT"}),
        (Field, {"TITLE", "BODY"}),
    ],
)
def test_other_enums_have_the_documented_members(enum_type: type[StrEnum], names: set[str]) -> None:
    assert {m.name for m in enum_type} == names


def test_constants() -> None:
    assert RULES_VERSION == "rules-1"
    assert RulesStage().name == "rules"
    assert DEFAULT_PROFILE.max_years == 2
    assert DEFAULT_PROFILE.target_families == frozenset(
        {
            RoleFamily.FULL_STACK,
            RoleFamily.BACKEND,
            RoleFamily.FRONTEND,
            RoleFamily.SOFTWARE_ENGINEER,
            RoleFamily.GENERIC,
        }
    )


def test_value_objects_are_frozen_slotted_dataclasses() -> None:
    samples: list[object] = [
        PostingForClassify(title="t", body_text="b"),
        NormalisedPosting(title="t", body_text="b"),
        Evidence(fact="role_family", field=Field.TITLE, start=0, end=1, text="t"),
        Facts(RoleFamily.BACKEND, None, Seniority.UNKNOWN, Method.NONE, (), "x"),
        DEFAULT_PROFILE,
    ]
    for sample in samples:
        assert dataclasses.is_dataclass(sample)
        assert not hasattr(sample, "__dict__")
        first_field = dataclasses.fields(sample)[0].name
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(sample, first_field, None)


@pytest.mark.parametrize(
    ("family", "years", "seniority", "expected"),
    [
        (RoleFamily.BACKEND, None, Seniority.ENTRY, True),
        (RoleFamily.BACKEND, 0, Seniority.UNKNOWN, True),
        (RoleFamily.BACKEND, 4, Seniority.UNKNOWN, True),
        (RoleFamily.BACKEND, None, Seniority.UNKNOWN, False),
        (RoleFamily.UNKNOWN, 1, Seniority.ENTRY, False),
        (RoleFamily.UNKNOWN, None, Seniority.UNKNOWN, False),
        (RoleFamily.OTHER, None, Seniority.SENIOR, True),
        (RoleFamily.OTHER, None, Seniority.UNKNOWN, True),
    ],
)
def test_decided_needs_a_family_and_either_seniority_or_years(
    family: RoleFamily, years: int | None, seniority: Seniority, expected: bool
) -> None:
    facts = Facts(family, years, seniority, Method.RULES, (), RULES_VERSION)
    assert facts.decided is expected

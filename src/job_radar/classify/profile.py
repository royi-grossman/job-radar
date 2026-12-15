"""What the user is looking for, and whether a posting's facts fit it."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from job_radar.classify.models import Facts, RoleFamily, Seniority, Verdict


@dataclass(slots=True, frozen=True)
class Profile:
    target_families: frozenset[RoleFamily]
    seniority: frozenset[Seniority]
    min_years: int = 0
    max_years: int | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> Self:
        """Build a profile from plain config data; missing keys take the default value."""
        unknown = sorted(set(data) - _KEYS)
        if unknown:
            raise ValueError(f"unknown profile keys: {', '.join(unknown)}")
        families = (
            _parse_families(data["target_families"])
            if "target_families" in data
            else DEFAULT_PROFILE.target_families
        )
        levels = (
            _parse_seniority(data["seniority"])
            if "seniority" in data
            else DEFAULT_PROFILE.seniority
        )
        min_years = (
            _parse_years("min_years", data["min_years"])
            if "min_years" in data
            else DEFAULT_PROFILE.min_years
        )
        max_years = (
            _parse_max_years(data["max_years"])
            if "max_years" in data
            else DEFAULT_PROFILE.max_years
        )
        if max_years is not None and max_years < min_years:
            raise ValueError("max_years must not be below min_years")
        return cls(families, levels, min_years, max_years)


_KEYS = frozenset({"target_families", "seniority", "min_years", "max_years"})


def _parse_families(value: object) -> frozenset[RoleFamily]:
    if isinstance(value, str) or not isinstance(value, list | tuple | set | frozenset):
        raise ValueError("target_families must be a list of family names")
    if not value:
        raise ValueError("target_families must not be empty")
    families: set[RoleFamily] = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"family name must be a string, got {item!r}")
        try:
            family = RoleFamily(item.strip().lower())
        except ValueError:
            raise ValueError(f"unknown role family {item!r}") from None
        if family == RoleFamily.UNKNOWN:
            raise ValueError("unknown is not a valid target family")
        families.add(family)
    return frozenset(families)


def _parse_seniority(value: object) -> frozenset[Seniority]:
    if isinstance(value, str) or not isinstance(value, list | tuple | set | frozenset):
        raise ValueError("seniority must be a list of levels")
    if not value:
        raise ValueError("seniority must not be empty")
    levels: set[Seniority] = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"seniority level must be a string, got {item!r}")
        try:
            level = Seniority(item.strip().lower())
        except ValueError:
            raise ValueError(f"unknown seniority {item!r}") from None
        if level == Seniority.UNKNOWN:
            raise ValueError("unknown is not a valid seniority")
        levels.add(level)
    return frozenset(levels)


MAX_YEARS = 100


def _parse_years(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_YEARS:
        raise ValueError(f"{name} must be a non-negative integer (at most 100), got {value!r}")
    return value


def _parse_max_years(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_YEARS:
        raise ValueError(
            f"max_years must be a non-negative integer or null (at most 100), got {value!r}"
        )
    return value


DEFAULT_PROFILE = Profile(
    target_families=frozenset(
        {
            RoleFamily.FULL_STACK,
            RoleFamily.BACKEND,
            RoleFamily.FRONTEND,
            RoleFamily.SOFTWARE_ENGINEER,
            RoleFamily.GENERIC,
        }
    ),
    seniority=frozenset({Seniority.ENTRY}),
    min_years=0,
    max_years=2,
)


def fit(facts: Facts, profile: Profile) -> Verdict:
    """Derive the verdict from facts and a profile; nothing else is read."""
    known_level = facts.seniority != Seniority.UNKNOWN
    if known_level and facts.seniority not in profile.seniority:
        return Verdict.UNFIT
    years = facts.min_years
    if years is not None:
        if profile.max_years is not None and years > profile.max_years:
            return Verdict.UNFIT
        if years < profile.min_years:
            return Verdict.UNFIT
    if facts.role_family == RoleFamily.UNKNOWN:
        return Verdict.UNKNOWN
    if facts.role_family not in profile.target_families:
        return Verdict.UNFIT
    if years is not None or known_level:
        return Verdict.FIT
    return Verdict.UNKNOWN

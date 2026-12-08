"""What the user is looking for, and whether a posting's facts fit it."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from job_radar.classify.models import Facts, RoleFamily, Seniority, Verdict


@dataclass(slots=True, frozen=True)
class Profile:
    target_families: frozenset[RoleFamily]
    max_years: int

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> Self:
        """Build a profile from plain config data; missing keys take the default value."""
        unknown = sorted(set(data) - _KEYS)
        if unknown:
            raise ValueError(f"unknown profile keys: {', '.join(unknown)}")
        families = _parse_families(data["target_families"]) if "target_families" in data else None
        max_years = _parse_max_years(data["max_years"]) if "max_years" in data else None
        return cls(
            target_families=DEFAULT_PROFILE.target_families if families is None else families,
            max_years=DEFAULT_PROFILE.max_years if max_years is None else max_years,
        )


_KEYS = frozenset({"target_families", "max_years"})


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


def _parse_max_years(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"max_years must be a non-negative integer, got {value!r}")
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
    max_years=2,
)


def fit(facts: Facts, profile: Profile) -> Verdict:
    """Derive the verdict from facts and a profile; nothing else is read."""
    if facts.seniority in (Seniority.SENIOR, Seniority.MID):
        return Verdict.UNFIT
    if facts.min_years is not None and facts.min_years > profile.max_years:
        return Verdict.UNFIT
    if facts.role_family == RoleFamily.UNKNOWN:
        return Verdict.UNKNOWN
    if facts.role_family not in profile.target_families:
        return Verdict.UNFIT
    if facts.min_years is not None or facts.seniority == Seniority.ENTRY:
        return Verdict.FIT
    return Verdict.UNKNOWN

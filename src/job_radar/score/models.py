"""Score vocabulary: factors, weights, inputs and breakdowns."""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Self

from job_radar.classify.api import Verdict


class Factor(StrEnum):
    VERDICT = "verdict"
    FRESHNESS = "freshness"
    CV_MATCH = "cv_match"
    EMPLOYER_TYPE = "employer_type"
    WARM_PATH = "warm_path"
    FUNDING = "funding"
    OPEN_OUTREACH = "open_outreach"


class EmployerType(StrEnum):
    VERY_SMALL_STARTUP = "very_small_startup"
    GROWING_STARTUP = "growing_startup"
    MID_SIZE = "mid_size"
    LARGE = "large"
    NON_TECH = "non_tech"
    SERVICE = "service"


_DEFAULT_EMPLOYER_POINTS: Mapping[EmployerType, float] = MappingProxyType(
    {
        EmployerType.LARGE: 10,
        EmployerType.MID_SIZE: 7,
        EmployerType.SERVICE: 7,
        EmployerType.NON_TECH: 5,
        EmployerType.GROWING_STARTUP: 3,
        EmployerType.VERY_SMALL_STARTUP: 2,
    }
)


def _default_employer_points() -> Mapping[EmployerType, float]:
    return _DEFAULT_EMPLOYER_POINTS


def _number(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError(f"{name} is too large") from None
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return number


def round_points(value: float) -> float:
    """Round to 2 decimals as a float, turning -0.0 into 0.0."""
    return round(value, 2) + 0.0


@dataclass(slots=True, frozen=True)
class ScoreWeights:
    """Points and thresholds for every factor; validated on creation."""

    verdict_fit: float = 40
    verdict_unknown: float = 15
    verdict_unfit: float = 0
    freshness_max: float = 25
    freshness_days: float = 7
    cv_max: float = 15
    cv_floor: float = 0.83
    cv_ceiling: float = 0.90
    employer_type: Mapping[EmployerType, float] = field(default_factory=_default_employer_points)
    warm_path: float = 20
    funding_max: float = 25
    funding_full_days: float = 90
    funding_zero_days: float = 180
    open_outreach: float = -30

    def __post_init__(self) -> None:
        for name in _NUMBER_FIELDS:
            _number(name, getattr(self, name))
        points = {
            t: _number(f"employer_type {t.value}", _DEFAULT_EMPLOYER_POINTS[t])
            for t in EmployerType
        }
        for key, value in self.employer_type.items():
            if not isinstance(key, EmployerType):
                raise ValueError(f"employer_type key must be an EmployerType, got {key!r}")
            points[key] = _number(f"employer_type {key.value}", value)
        if any(p < 0 for p in points.values()):
            raise ValueError("employer_type points must not be negative")
        object.__setattr__(self, "employer_type", MappingProxyType(points))
        if self.freshness_days <= 0:
            raise ValueError("freshness_days must be greater than 0")
        if not 0 <= self.cv_floor < self.cv_ceiling <= 1:
            raise ValueError("cv thresholds must satisfy 0 <= cv_floor < cv_ceiling <= 1")
        if not 0 <= self.funding_full_days < self.funding_zero_days:
            raise ValueError("funding days must satisfy 0 <= full < zero")
        if self.open_outreach > 0:
            raise ValueError("open_outreach must not be positive")
        for name in _NON_NEGATIVE_FIELDS:
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")

    def __hash__(self) -> int:
        scalars = tuple(getattr(self, name) for name in _NUMBER_FIELDS)
        return hash((scalars, frozenset(self.employer_type.items())))

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> Self:
        """Build weights from plain config data; missing keys take the default value."""
        if not isinstance(data, Mapping):
            raise ValueError("score weights must be a mapping")
        unknown = sorted(str(key) for key in data if key not in _KEYS)
        if unknown:
            raise ValueError(f"unknown score weight keys: {', '.join(unknown)}")
        values: dict[str, object] = {}
        for name in _NUMBER_FIELDS:
            if name in data:
                values[name] = _number(name, data[name])
        if "employer_type" in data:
            values["employer_type"] = _parse_employer_points(data["employer_type"])
        return cls(**values)  # type: ignore[arg-type]


_NUMBER_FIELDS = (
    "verdict_fit",
    "verdict_unknown",
    "verdict_unfit",
    "freshness_max",
    "freshness_days",
    "cv_max",
    "cv_floor",
    "cv_ceiling",
    "warm_path",
    "funding_max",
    "funding_full_days",
    "funding_zero_days",
    "open_outreach",
)
_KEYS = frozenset((*_NUMBER_FIELDS, "employer_type"))
_NON_NEGATIVE_FIELDS = (
    "verdict_fit",
    "verdict_unknown",
    "verdict_unfit",
    "freshness_max",
    "cv_max",
    "warm_path",
    "funding_max",
)


def _parse_employer_points(value: object) -> dict[EmployerType, float]:
    if not isinstance(value, Mapping):
        raise ValueError("employer_type must be a mapping of type names to numbers")
    points: dict[EmployerType, float] = {}
    for name, number in value.items():
        if not isinstance(name, str):
            raise ValueError(f"employer type name must be a string, got {name!r}")
        try:
            kind = EmployerType(name.strip().lower())
        except ValueError:
            raise ValueError(f"unknown employer type {name!r}") from None
        if kind in points:
            raise ValueError(f"employer type {kind.value!r} given more than once")
        points[kind] = _number(f"employer_type {kind.value}", number)
    return points


DEFAULT_WEIGHTS = ScoreWeights()


def require_aware(name: str, value: datetime | None) -> None:
    """Reject naive datetimes; every timestamp in this module is timezone-aware."""
    if value is not None and value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


@dataclass(slots=True, frozen=True)
class ScoreInput:
    verdict: Verdict
    freshness_date: datetime | None
    cv_similarity: float | None
    employer_type: EmployerType | None
    has_warm_path: bool
    latest_funding_at: datetime | None
    has_open_outreach: bool

    def __post_init__(self) -> None:
        require_aware("freshness_date", self.freshness_date)
        require_aware("latest_funding_at", self.latest_funding_at)


@dataclass(slots=True, frozen=True)
class FactorScore:
    factor: Factor
    points: float
    reason: str


@dataclass(slots=True, frozen=True)
class ScoreBreakdown:
    total: float
    factors: tuple[FactorScore, ...]

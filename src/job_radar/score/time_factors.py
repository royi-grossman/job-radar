"""Factors that depend on how long ago something happened."""

from datetime import datetime

from job_radar.feeds.api import Ats
from job_radar.score.models import Factor, FactorScore, ScoreWeights, require_aware, round_points

_SECONDS_PER_DAY = 86400.0


def freshness_date(
    *,
    ats: Ats,
    first_seen_at: datetime,
    published_at: datetime | None,
    seen_in_first_sync: bool,
) -> datetime | None:
    """When the posting went up, as best we can tell; None when its age is unknown."""
    require_aware("first_seen_at", first_seen_at)
    require_aware("published_at", published_at)
    if not seen_in_first_sync:
        return first_seen_at
    if ats == Ats.COMEET:
        return None  # Comeet dates change on every edit
    if published_at is not None and published_at <= first_seen_at:
        return published_at
    return None


def _age_days(then: datetime, now: datetime) -> float:
    return (now - then).total_seconds() / _SECONDS_PER_DAY


def _plural_days(days: int) -> str:
    return "1 day" if days == 1 else f"{days} days"


def freshness_points(date: datetime | None, now: datetime, w: ScoreWeights) -> FactorScore:
    require_aware("now", now)
    require_aware("date", date)
    if date is None:
        return FactorScore(Factor.FRESHNESS, 0.0, "age unknown")
    age = _age_days(date, now)
    if age <= 0:
        return FactorScore(Factor.FRESHNESS, round_points(w.freshness_max), "seen today")
    points = round_points(w.freshness_max * max(0.0, 1 - age / w.freshness_days))
    if points <= 0:
        return FactorScore(Factor.FRESHNESS, points, f"older than {w.freshness_days:g} days")
    days = int(age)
    reason = "seen today" if days == 0 else f"seen {_plural_days(days)} ago"
    return FactorScore(Factor.FRESHNESS, points, reason)


def funding_points(latest: datetime | None, now: datetime, w: ScoreWeights) -> FactorScore:
    require_aware("now", now)
    require_aware("latest", latest)
    if latest is None:
        return FactorScore(Factor.FUNDING, 0.0, "no recent funding")
    age = _age_days(latest, now)
    if age <= w.funding_full_days:
        points = w.funding_max
    elif age >= w.funding_zero_days:
        points = 0.0
    else:
        span = w.funding_zero_days - w.funding_full_days
        points = w.funding_max * (1 - (age - w.funding_full_days) / span)
    points = round_points(points)
    if points <= 0:
        return FactorScore(Factor.FUNDING, 0.0, "no recent funding")
    days = max(0, int(age))
    when = "today" if days == 0 else f"{_plural_days(days)} ago"
    return FactorScore(Factor.FUNDING, points, f"funding announced {when}")

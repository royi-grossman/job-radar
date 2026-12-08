"""Public surface of the resolve module; other modules import only from here."""

from job_radar.resolve.models import MatchOutcome, MatchThresholds, NameMatch
from job_radar.resolve.names import best_match, match_names, normalise_company_name

__all__ = [
    "MatchOutcome",
    "MatchThresholds",
    "NameMatch",
    "best_match",
    "match_names",
    "normalise_company_name",
]

"""The rules stage: reads facts from a normalised posting."""

from job_radar.classify.family import find_family
from job_radar.classify.models import Evidence, Facts, Method, NormalisedPosting
from job_radar.classify.seniority import find_seniority
from job_radar.classify.years import find_min_years

RULES_VERSION = "rules-1"


class RulesStage:
    """Role family, seniority and minimum years from fixed word lists; never judges fit."""

    name = "rules"

    def facts(self, p: NormalisedPosting) -> Facts:
        """Always returns facts; they may be undecided."""
        family, family_evidence = find_family(p.title)
        seniority, seniority_evidence = find_seniority(p)
        min_years, years_evidence = find_min_years(p)
        evidence: tuple[Evidence, ...] = tuple(
            e for e in (family_evidence, seniority_evidence, years_evidence) if e is not None
        )
        return Facts(family, min_years, seniority, Method.RULES, evidence, RULES_VERSION)

    def decide(self, p: NormalisedPosting) -> Facts | None:
        """The facts when they are decided, else `None` so a later stage can try."""
        facts = self.facts(p)
        return facts if facts.decided else None

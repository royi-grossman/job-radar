"""Factors that do not depend on time: verdict, CV match, employer type and the two flags."""

import math

from job_radar.classify.api import Verdict
from job_radar.score.models import EmployerType, Factor, FactorScore, ScoreWeights, round_points

_VERDICT_REASONS = {
    Verdict.FIT: "fits your profile",
    Verdict.UNKNOWN: "fit unknown",
    Verdict.UNFIT: "does not fit your profile",
}


def verdict_points(verdict: Verdict, w: ScoreWeights) -> FactorScore:
    points = {
        Verdict.FIT: w.verdict_fit,
        Verdict.UNKNOWN: w.verdict_unknown,
        Verdict.UNFIT: w.verdict_unfit,
    }[verdict]
    return FactorScore(Factor.VERDICT, round_points(points), _VERDICT_REASONS[verdict])


def cv_match_points(similarity: float | None, w: ScoreWeights) -> FactorScore:
    if similarity is None or not math.isfinite(similarity):
        return FactorScore(Factor.CV_MATCH, 0.0, "no CV match yet")
    fraction = (similarity - w.cv_floor) / (w.cv_ceiling - w.cv_floor)
    points = w.cv_max * min(1.0, max(0.0, fraction))
    return FactorScore(Factor.CV_MATCH, round_points(points), f"CV similarity {similarity:.2f}")


def employer_type_points(t: EmployerType | None, w: ScoreWeights) -> FactorScore:
    if t is None:
        return FactorScore(Factor.EMPLOYER_TYPE, 0.0, "employer type unknown")
    return FactorScore(
        Factor.EMPLOYER_TYPE, round_points(w.employer_type[t]), t.value.replace("_", " ")
    )


def warm_path_points(has: bool, w: ScoreWeights) -> FactorScore:
    if has:
        return FactorScore(Factor.WARM_PATH, round_points(w.warm_path), "you have a warm path")
    return FactorScore(Factor.WARM_PATH, 0.0, "no warm path")


def open_outreach_points(has: bool, w: ScoreWeights) -> FactorScore:
    if has:
        return FactorScore(
            Factor.OPEN_OUTREACH,
            round_points(w.open_outreach),
            "you already have an open outreach at this company",
        )
    return FactorScore(Factor.OPEN_OUTREACH, 0.0, "no open outreach")

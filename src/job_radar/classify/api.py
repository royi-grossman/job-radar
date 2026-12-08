"""Public surface of the classify module; other modules import only from here."""

from job_radar.classify.chain import ClassifierStage, run_chain
from job_radar.classify.models import (
    Evidence,
    Facts,
    Field,
    Method,
    NormalisedPosting,
    PostingForClassify,
    RoleFamily,
    Seniority,
    Verdict,
)
from job_radar.classify.normalise import normalise, normalise_posting
from job_radar.classify.profile import DEFAULT_PROFILE, Profile, fit
from job_radar.classify.rules import RULES_VERSION, RulesStage

__all__ = [
    "DEFAULT_PROFILE",
    "RULES_VERSION",
    "ClassifierStage",
    "Evidence",
    "Facts",
    "Field",
    "Method",
    "NormalisedPosting",
    "PostingForClassify",
    "Profile",
    "RoleFamily",
    "RulesStage",
    "Seniority",
    "Verdict",
    "fit",
    "normalise",
    "normalise_posting",
    "run_chain",
]

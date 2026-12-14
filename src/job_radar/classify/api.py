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
from job_radar.classify.normalise import (
    MappedText,
    normalise,
    normalise_posting,
    normalise_with_map,
    original_range,
)
from job_radar.classify.profile import DEFAULT_PROFILE, Profile, fit
from job_radar.classify.rules import RULES_VERSION, RulesStage
from job_radar.classify.sections import SectionKind, line_kinds

__all__ = [
    "DEFAULT_PROFILE",
    "RULES_VERSION",
    "ClassifierStage",
    "Evidence",
    "Facts",
    "Field",
    "MappedText",
    "Method",
    "NormalisedPosting",
    "PostingForClassify",
    "Profile",
    "RoleFamily",
    "RulesStage",
    "SectionKind",
    "Seniority",
    "Verdict",
    "fit",
    "line_kinds",
    "normalise",
    "normalise_posting",
    "normalise_with_map",
    "original_range",
    "run_chain",
]

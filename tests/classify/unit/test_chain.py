# ruff: noqa: RUF001  # Hebrew letters are intended here
from job_radar.classify.api import (
    DEFAULT_PROFILE,
    RULES_VERSION,
    Facts,
    Field,
    Method,
    NormalisedPosting,
    PostingForClassify,
    Profile,
    RoleFamily,
    RulesStage,
    Seniority,
    Verdict,
    fit,
    normalise_posting,
    run_chain,
)


class FakeStage:
    name = "fake"

    def __init__(self, result: Facts | None) -> None:
        self.result = result
        self.seen: list[NormalisedPosting] = []

    def decide(self, p: NormalisedPosting) -> Facts | None:
        self.seen.append(p)
        return self.result


LLM_FACTS = Facts(RoleFamily.BACKEND, 1, Seniority.MID, Method.LLM, (), "llm-1")


def test_rules_decide_and_later_stages_are_not_called() -> None:
    fake = FakeStage(LLM_FACTS)
    facts = run_chain(PostingForClassify("Junior Backend Developer", ""), [RulesStage(), fake])
    assert facts.method == Method.RULES
    assert fake.seen == []


def test_later_stage_runs_when_rules_are_undecided_and_sees_normalised_text() -> None:
    fake = FakeStage(LLM_FACTS)
    facts = run_chain(PostingForClassify("Backend  Developer", "a  b"), [RulesStage(), fake])
    assert facts == LLM_FACTS
    assert fake.seen == [NormalisedPosting("Backend Developer", "a b")]


def test_undecided_chain_keeps_rules_facts_with_method_none() -> None:
    facts = run_chain(PostingForClassify("Backend Developer", "Python"), [RulesStage()])
    assert facts.method == Method.NONE
    assert facts.role_family == RoleFamily.BACKEND
    assert facts.version == RULES_VERSION
    assert fit(facts, DEFAULT_PROFILE) == Verdict.UNKNOWN


def test_undecided_chain_with_a_fake_stage_still_keeps_rules_facts() -> None:
    facts = run_chain(PostingForClassify("Backend Developer", ""), [FakeStage(None), RulesStage()])
    assert facts.method == Method.NONE
    assert facts.role_family == RoleFamily.BACKEND


def test_without_rules_stage_the_fallback_has_version_none() -> None:
    for stages in ([], [FakeStage(None)]):
        facts = run_chain(PostingForClassify("Backend Developer", ""), stages)
        assert facts == Facts(RoleFamily.UNKNOWN, None, Seniority.UNKNOWN, Method.NONE, (), "none")


def test_rules_stage_name() -> None:
    assert RulesStage().name == "rules"


def test_senior_example_end_to_end() -> None:
    facts = run_chain(
        PostingForClassify("Senior Backend Engineer", "You will mentor junior developers"),
        [RulesStage()],
    )
    assert (facts.role_family, facts.seniority) == (RoleFamily.BACKEND, Seniority.SENIOR)
    assert fit(facts, DEFAULT_PROFILE) == Verdict.UNFIT


def test_hebrew_full_stack_example_end_to_end() -> None:
    facts = run_chain(PostingForClassify("מפתח/ת Full Stack", "עד שנתיים ניסיון"), [RulesStage()])
    assert facts.role_family == RoleFamily.FULL_STACK
    assert facts.min_years == 0
    assert fit(facts, DEFAULT_PROFILE) == Verdict.FIT


def test_junior_data_engineer_fit_depends_on_profile() -> None:
    facts = run_chain(PostingForClassify("Junior Data Engineer", ""), [RulesStage()])
    assert fit(facts, DEFAULT_PROFILE) == Verdict.UNFIT
    assert (
        fit(facts, Profile(frozenset({RoleFamily.DATA}), DEFAULT_PROFILE.seniority, 0, 2))
        == Verdict.FIT
    )


def test_evidence_text_equals_the_normalised_field_slice() -> None:
    posting = PostingForClassify(
        "מפתח/ת Full Stack ג'וניור", "Requirements: 3+ years of experience.\nמבקשים בוגר טרי"
    )
    normalised = normalise_posting(posting)
    facts = run_chain(posting, [RulesStage()])
    assert {e.fact for e in facts.evidence} == {"role_family", "seniority", "min_years"}
    for e in facts.evidence:
        field = normalised.title if e.field == Field.TITLE else normalised.body_text
        assert e.text
        assert field[e.start : e.end] == e.text

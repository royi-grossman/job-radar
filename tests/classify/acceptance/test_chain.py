"""The stage chain: stages run in order, rules facts are kept as the fallback."""

from job_radar.classify.api import (
    DEFAULT_PROFILE,
    RULES_VERSION,
    Facts,
    Method,
    NormalisedPosting,
    PostingForClassify,
    RoleFamily,
    RulesStage,
    Seniority,
    Verdict,
    fit,
    run_chain,
)

from .support import normalised, rules_facts

FALLBACK = Facts(RoleFamily.UNKNOWN, None, Seniority.UNKNOWN, Method.NONE, (), "none")


class FakeStage:
    def __init__(self, name: str, result: Facts | None) -> None:
        self.name = name
        self.result = result
        self.seen: list[NormalisedPosting] = []

    def decide(self, p: NormalisedPosting) -> Facts | None:
        self.seen.append(p)
        return self.result


def llm_facts() -> Facts:
    return Facts(RoleFamily.BACKEND, 1, Seniority.MID, Method.LLM, (), "fake-1")


def posting(title: str, body: str = "") -> PostingForClassify:
    return PostingForClassify(title=title, body_text=body)


def test_rules_stage_decides_when_seniority_or_years_are_known() -> None:
    stage = RulesStage()
    decided = stage.decide(normalised("Junior Developer"))
    assert decided is not None
    assert decided.method is Method.RULES
    assert stage.decide(normalised("Backend Developer", "We build things.")) is None
    other = stage.decide(normalised("Receptionist"))
    assert other is not None
    assert other.role_family is RoleFamily.OTHER


def test_rules_facts_always_return_rules_method_and_version() -> None:
    for title, body in (("Junior Developer", ""), ("Backend Developer", "x"), ("", "")):
        facts = rules_facts(title, body)
        assert facts.method is Method.RULES
        assert facts.version == "rules-1"


def test_fake_stage_after_rules_is_not_called_when_rules_decide() -> None:
    fake = FakeStage("fake", llm_facts())
    result = run_chain(posting("Junior Backend Developer"), [RulesStage(), fake])
    assert result.method is Method.RULES
    assert result.seniority is Seniority.ENTRY
    assert fake.seen == []


def test_fake_stage_after_rules_is_called_when_rules_are_undecided() -> None:
    fake = FakeStage("fake", llm_facts())
    result = run_chain(posting("Backend Developer", "We build things."), [RulesStage(), fake])
    assert result == llm_facts()
    assert len(fake.seen) == 1


def test_undecided_chain_keeps_partial_rules_facts_with_method_none() -> None:
    fake = FakeStage("fake", None)
    result = run_chain(posting("Backend Developer", "We build things."), [RulesStage(), fake])
    assert len(fake.seen) == 1
    assert result.method is Method.NONE
    assert result.role_family is RoleFamily.BACKEND
    assert result.min_years is None
    assert result.seniority is Seniority.UNKNOWN
    expected = rules_facts("Backend Developer", "We build things.")
    assert result.evidence == expected.evidence
    assert result.version == RULES_VERSION
    assert fit(result, DEFAULT_PROFILE) is Verdict.UNKNOWN


def test_rules_only_chain_on_undecided_posting() -> None:
    result = run_chain(posting("Backend Developer"), [RulesStage()])
    assert result.method is Method.NONE
    assert result.role_family is RoleFamily.BACKEND
    assert fit(result, DEFAULT_PROFILE) is Verdict.UNKNOWN


def test_first_non_none_result_wins_and_later_stages_are_skipped() -> None:
    first = FakeStage("first", None)
    second = FakeStage("second", llm_facts())
    third = FakeStage("third", FALLBACK)
    result = run_chain(posting("x"), [first, second, third])
    assert result == llm_facts()
    assert len(first.seen) == 1
    assert len(second.seen) == 1
    assert third.seen == []


def test_stage_before_rules_that_returns_none_lets_rules_run() -> None:
    first = FakeStage("first", None)
    result = run_chain(posting("Junior Developer"), [first, RulesStage()])
    assert len(first.seen) == 1
    assert result.method is Method.RULES


def test_stages_receive_the_normalised_posting_once() -> None:
    first = FakeStage("first", None)
    second = FakeStage("second", None)
    run_chain(posting("מפתח/ת  Go", "a \t b\x00"), [first, second])
    assert first.seen == [NormalisedPosting(title="מפתח מפתחת Go", body_text="a b")]
    assert second.seen == first.seen


def test_chain_without_rules_stage_falls_back_to_unknown_facts() -> None:
    fake = FakeStage("fake", None)
    result = run_chain(posting("Junior Developer"), [fake])
    assert result == FALLBACK
    assert fit(result, DEFAULT_PROFILE) is Verdict.UNKNOWN


def test_empty_stage_list_gives_the_fallback() -> None:
    assert run_chain(posting("Junior Developer"), []) == FALLBACK

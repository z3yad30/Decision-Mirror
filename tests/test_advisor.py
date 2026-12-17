"""Tests for the Advisor role (C5).

Every test uses FakeChatClient, so nothing here reaches the network (an autouse
fixture makes any socket connection fail the test). The data is the synthetic
Omar scenario and the synthetic quiz-only and below-minimum users from
common/synthetic.py. These tests check the validator and the way the role is
wired. They say nothing about how good a real model's advice is: that is the
F3 human evaluation.
"""
from __future__ import annotations

import ast
import json
import socket
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import pytest

from decision_mirror.advisory import advisor
from decision_mirror.advisory.advisor import (
    SENTENCE_NO_SIMILAR,
    SENTENCE_QUIZ_ONLY,
    AdvisorOutputError,
    advise,
    assess_history,
    build_payload,
    load_advisor_prompt,
    required_sentences,
    validate_advice,
)
from decision_mirror.app.schemas import AdviceResponse
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import Source, TraitId, TraitObservation
from decision_mirror.common.synthetic import build_synthetic_users
from decision_mirror.profiling.aggregation import compute_profile
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.retrieval.retrieval import (
    RelevantDecision,
    RetrievedTrait,
    find_relevant,
)
from decision_mirror.storage.sqlite_store import SQLiteStore

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = Settings()

CONTEXT = (
    "I need a place to work. A coworking space offers a 12-month contract, a "
    "private studio rents month to month, or I can keep working at home."
)
OPTIONS = [
    "Join a coworking space on a 12-month contract",
    "Rent a private studio month to month",
    "Keep working from home",
]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)


# ---------------------------------------------------------------- synthetic data
def _user(user_id: str) -> dict:
    return next(u for u in build_synthetic_users(42) if u["user_id"] == user_id)


def _observations(user: dict, decisions: int | None = None) -> list[TraitObservation]:
    result: list[TraitObservation] = []
    for item in user.get("quiz_observations", []):
        result.append(
            TraitObservation(
                trait_id=item["trait_id"],
                score=item["score"],
                confidence=item["confidence"],
                evidence=["Synthetic quiz answer"],
                context_notes="Synthetic quiz observation.",
                source=Source.QUIZ,
            )
        )
    for decision in user["decisions"][:decisions]:
        for trait_id, entry in decision["traits"].items():
            if entry["score"] is None:
                continue
            result.append(
                TraitObservation(
                    trait_id=trait_id,
                    score=entry["score"],
                    confidence=entry["confidence"],
                    evidence=["Synthetic decision evidence"],
                    context_notes="Synthetic decision observation.",
                    source=Source.DECISION,
                )
            )
    return result


def _evidence(user_id: str, decisions: int | None = None):
    user = _user(user_id)
    profile = compute_profile(_observations(user, decisions), SETTINGS)
    t06 = compute_t06(deepcopy(user["decisions"][:decisions]), SETTINGS)
    return profile, t06


def _similar(*ids: str) -> list[RelevantDecision]:
    texts = {
        "SYN_OMAR_08": "I shared a workroom to keep the recurring monthly cost manageable.",
        "SYN_OMAR_01": "I took a smaller workshop room after comparing several lease terms.",
        "SYN_OMAR_06": "I chose a flexible evening course instead of the fixed-term cohort.",
    }
    return [
        RelevantDecision(
            decision_id=decision_id,
            date=datetime(2025, 9, 11, tzinfo=timezone.utc),
            text=texts[decision_id],
            traits=(RetrievedTrait("T01", 0.29, 0.8), RetrievedTrait("T04", 0.42, 0.83)),
            similarity=0.7 - 0.05 * index,
        )
        for index, decision_id in enumerate(ids)
    ]


@pytest.fixture
def omar():
    return _evidence("SYN_OMAR")


@pytest.fixture
def omar_similar():
    return _similar("SYN_OMAR_08", "SYN_OMAR_01")


# ---------------------------------------------------------------- replies
def reply(**overrides) -> str:
    """A valid reply for OPTIONS with an established profile and two similar decisions."""
    data = {
        "pattern": (
            "Omar's trait scores sit low on risk tolerance [T01] and high on time "
            "horizon [T02], and two similar decisions chose lower recurring cost "
            "[SYN_OMAR_08, SYN_OMAR_01]."
        ),
        "tension": (
            "Self-consistency [T06] shows a recent shift on time horizon, while the "
            "context offers a fixed 12-month commitment."
        ),
        "ranked_options": [
            {
                "option": OPTIONS[1],
                "rank": 1,
                "justification": "A month to month rent fits the low risk tolerance [T01] and echoes [SYN_OMAR_08].",
            },
            {
                "option": OPTIONS[2],
                "rank": 2,
                "justification": "Working at home keeps costs flat, as in [SYN_OMAR_01], with no commitment [T01].",
            },
            {
                "option": OPTIONS[0],
                "rank": 3,
                "justification": "A 12-month contract adds a fixed commitment against the shorter horizon preferences [T02].",
            },
        ],
    }
    data.update(overrides)
    return json.dumps(data)


def validate(raw: str, *, traits=("T01", "T02", "T03", "T04", "T05", "T06"),
             decisions=("SYN_OMAR_08", "SYN_OMAR_01"), required=(), options=OPTIONS):
    return validate_advice(
        raw,
        options=options,
        citable_trait_ids=list(traits),
        citable_decision_ids=list(decisions),
        required=list(required),
    )


def run(client_replies, evidence, similar, *, options=OPTIONS, **kwargs):
    profile, t06 = evidence
    client = FakeChatClient(client_replies)
    result = advise(
        client=client,
        context=CONTEXT,
        options=options,
        profile=profile,
        t06=t06,
        similar=similar,
        settings=SETTINGS,
        **kwargs,
    )
    return result, client


def reasons(excinfo) -> str:
    return " | ".join(excinfo.value.errors)


# ================================================================ 1. valid response
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_valid_response_is_returned_as_the_existing_advice_schema(omar, omar_similar):
    result, client = run([reply()], omar, omar_similar)
    assert isinstance(result, AdviceResponse)
    assert result.options == OPTIONS
    assert [item.rank for item in result.ranked_options] == [1, 2, 3]
    assert result.ranked_options[0].option == OPTIONS[1]
    assert "[T01]" in result.pattern
    assert client.call_count == 1


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_role_sends_the_prompt_and_only_the_evidence(omar, omar_similar):
    _, client = run([reply()], omar, omar_similar)
    system, user = client.calls[0]["messages"]
    assert system["role"] == "system" and system["content"] == load_advisor_prompt()[0]
    payload = json.loads(user["content"])
    assert payload["options"] == OPTIONS
    assert payload["context"] == CONTEXT
    assert payload["citable_ids"]["decisions"] == ["SYN_OMAR_08", "SYN_OMAR_01"]
    assert payload["citable_ids"]["traits"] == ["T01", "T02", "T03", "T04", "T05", "T06"]
    assert client.calls[0]["temperature"] == 0.0
    assert "user_id" not in user["content"] and "SYN_OMAR\"" not in user["content"]


# ================================================================ 2. every option exactly once
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts a ranked option list with per-option justifications")
def test_every_option_appears_exactly_once_in_the_result(omar, omar_similar):
    result, _ = run([reply()], omar, omar_similar)
    names = [item.option for item in result.ranked_options]
    assert sorted(names) == sorted(OPTIONS)
    assert len(names) == len(set(names))


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts a ranked option list with per-option justifications")
def test_result_is_ordered_by_rank_even_if_the_reply_is_not(omar, omar_similar):
    data = json.loads(reply())
    data["ranked_options"].reverse()
    result, _ = run([json.dumps(data)], omar, omar_similar)
    assert [item.rank for item in result.ranked_options] == [1, 2, 3]


# ================================================================ 3. skipped option
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts that a skipped option is reported inside a ranking")
def test_rule_skipped_option_is_rejected():
    data = json.loads(reply())
    data["ranked_options"].pop()
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert error.value.failure_type == "semantic_violation"
    assert "missing from the ranking" in reasons(error)
    assert OPTIONS[0] in reasons(error)


# ================================================================ 4. duplicated option
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts that a duplicated option is reported inside a ranking")
def test_rule_duplicated_option_is_rejected():
    data = json.loads(reply())
    data["ranked_options"][2]["option"] = OPTIONS[1]
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "appears more than once" in reasons(error)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts a ranked option list with per-option justifications")
def test_an_option_that_was_not_offered_is_rejected():
    data = json.loads(reply())
    data["ranked_options"][2]["option"] = "Move abroad"
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "was not offered" in reasons(error)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts a ranked option list with per-option justifications")
@pytest.mark.parametrize("ranks", [[1, 2, 2], [1, 2, 4], [0, 1, 2], [2, 3, 4]])
def test_ranks_must_run_from_one_without_gaps_or_repeats(ranks):
    data = json.loads(reply())
    for entry, rank in zip(data["ranked_options"], ranks):
        entry["rank"] = rank
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "ranks must be 1..n" in reasons(error)


# ================================================================ 5. unknown trait citation
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_rule_trait_that_was_not_sent_is_rejected_in_brackets():
    data = json.loads(reply())
    data["ranked_options"][0]["justification"] = "Fits the profile [T07]."
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "unknown evidence: [T07]" in reasons(error)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts that a trait without a score cannot be cited in the reading")
def test_a_trait_without_a_score_cannot_be_cited():
    profile, t06 = _evidence("SYN_OMAR", decisions=None)
    payload = build_payload(
        context=CONTEXT, options=OPTIONS, profile=profile, t06=t06,
        similar=[], history=assess_history(profile, SETTINGS),
    )
    assert "T03" in payload["citable_ids"]["traits"]  # Omar has a T03 score
    # A quiz-only user with a missing trait: the trait is sent as not citable.
    quiz_profile, quiz_t06 = _evidence("SYN_QUIZ_ONLY")
    cut = {k: v for k, v in quiz_profile.items() if k != TraitId.T03}
    payload = build_payload(
        context=CONTEXT, options=OPTIONS, profile=cut, t06=quiz_t06,
        similar=[], history=assess_history(cut, SETTINGS),
    )
    assert "T03" not in payload["citable_ids"]["traits"]
    assert payload["profile"]["T03"]["score"] is None
    data = json.loads(reply())
    data["ranked_options"][0]["justification"] = "Fits the profile [T03]."
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data), traits=payload["citable_ids"]["traits"])
    assert "unknown evidence: [T03]" in reasons(error)


def test_t06_cannot_be_cited_when_it_is_hidden():
    profile, t06 = _evidence("SYN_OMAR", decisions=3)  # fewer than 4 usable decisions
    payload = build_payload(
        context=CONTEXT, options=OPTIONS, profile=profile, t06=t06,
        similar=[], history=assess_history(profile, SETTINGS),
    )
    assert "T06" not in payload["citable_ids"]["traits"]
    assert payload["t06"]["citable_as"] is None


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_a_bare_trait_id_that_was_not_sent_is_rejected():
    data = json.loads(reply())
    data["pattern"] = "Omar's T09 tendency is high [T01]."
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "unknown trait id: T09" in reasons(error)


# ================================================================ 6. unknown decision citation
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_rule_decision_that_was_not_returned_is_rejected():
    data = json.loads(reply())
    data["ranked_options"][1]["justification"] = "Matches what happened in [SYN_OMAR_99]."
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "unknown evidence: [SYN_OMAR_99]" in reasons(error)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_text_in_brackets_that_is_not_evidence_is_rejected():
    data = json.loads(reply())
    data["tension"] = "Costs are fixed [see notes] while the horizon is short [T02]."
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "unknown evidence" in reasons(error)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts bracket citations in the reading")
def test_a_justification_without_any_citation_is_rejected():
    data = json.loads(reply())
    data["ranked_options"][0]["justification"] = "It fits the stated tendencies."
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "cites no evidence" in reasons(error)


# ================================================================ 7. judgment language
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: fixture is the one-paragraph, citation-bearing reply the redesign replaces")
@pytest.mark.parametrize("word", ["good", "bad", "irrational", "inconsistent"])
@pytest.mark.parametrize("place", ["pattern", "tension", "justification"])
def test_rule_judgment_language_is_rejected(word, place):
    data = json.loads(reply())
    sentence = f"This is a {word} choice [T01]."
    if place == "justification":
        data["ranked_options"][0]["justification"] = sentence
    else:
        data[place] = sentence
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert error.value.failure_type == "semantic_violation"
    assert f"judgment language: {word!r}" in reasons(error)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: fixture is the one-paragraph, citation-bearing reply the redesign replaces")
def test_judgment_words_are_matched_in_any_case_but_not_inside_other_words():
    data = json.loads(reply())
    data["tension"] = "The plan is BAD for the horizon [T02]."
    with pytest.raises(AdvisorOutputError):
        validate(json.dumps(data))
    data["tension"] = "The goodwill clause and a badge fee [T02] are neutral facts, and consistency [T06] is stable."
    assert validate(json.dumps(data)).tension.startswith("The goodwill")


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts bracket citations in the reading")
def test_a_citation_id_that_contains_a_judgment_word_is_not_flagged():
    raw = reply()
    result = validate(raw, decisions=("SYN_OMAR_08", "SYN_OMAR_01"))
    assert result
    data = json.loads(raw)
    data["ranked_options"][0]["justification"] = "Echoes [good-1] closely."
    assert validate(json.dumps(data), decisions=("SYN_OMAR_08", "SYN_OMAR_01", "good-1"))


# ================================================================ 8. malformed JSON
@pytest.mark.parametrize(
    "raw, failure",
    [
        ("this is not json", "not_json"),
        # A code fence and a sentence around the object are accepted now: the
        # shared reader (common/json_reply) strips the fence and takes the
        # outermost object, which Stage 2 asks for.
        ('{"pattern": "a", "pattern": "b"}', "not_json"),
        ('{"pattern": NaN}', "not_json"),
        ("", "empty_response"),
        ("   \n", "empty_response"),
    ],
)
def test_rule_malformed_json_is_rejected(raw, failure):
    with pytest.raises(AdvisorOutputError) as error:
        validate(raw)
    assert error.value.failure_type == failure


@pytest.mark.parametrize("raw", ["[]", '"text"', "42", "null"])
def test_json_that_is_not_an_object_is_rejected(raw):
    with pytest.raises(AdvisorOutputError) as error:
        validate(raw)
    assert error.value.failure_type == "schema_violation"


# ================================================================ 9. missing fields and structure
@pytest.mark.parametrize(
    "field",
    [
        "pattern",
        "tension",
        pytest.param(
            "ranked_options",
            marks=pytest.mark.xfail(
                strict=True,
                reason="P0-4 replaced in Stage 4: asserts the ranked reply schema",
            ),
        ),
    ],
)
def test_rule_missing_required_field_is_rejected(field):
    data = json.loads(reply())
    del data[field]
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert error.value.failure_type == "schema_violation"
    assert f"missing required field: {field}" in reasons(error)


@pytest.mark.parametrize("field", ["option", "rank", "justification"])
def test_rule_missing_field_inside_a_ranking_entry_is_rejected(field):
    data = json.loads(reply())
    del data["ranked_options"][0][field]
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert error.value.failure_type == "schema_violation"
    assert f"is missing {field}" in reasons(error)


def test_unexpected_fields_and_wrong_types_are_rejected():
    data = json.loads(reply())
    data["confidence"] = 0.9
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "unexpected field: confidence" in reasons(error)

    for bad in (
        {"pattern": ""},
        {"tension": 5},
        {"ranked_options": []},
        {"ranked_options": "none"},
    ):
        with pytest.raises(AdvisorOutputError) as error:
            validate(reply(**bad))
        assert error.value.failure_type == "schema_violation"

    data = json.loads(reply())
    data["ranked_options"][0]["rank"] = "1"
    with pytest.raises(AdvisorOutputError) as error:
        validate(json.dumps(data))
    assert "rank must be an integer" in reasons(error)
    data["ranked_options"][0]["rank"] = True
    with pytest.raises(AdvisorOutputError):
        validate(json.dumps(data))


# ================================================================ 10. empty retrieval
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts a ranked option list with per-option justifications")
def test_empty_retrieval_says_so_and_still_ranks_the_options(omar):
    pattern = (
        f"{SENTENCE_NO_SIMILAR} Omar's low risk tolerance [T01] and shorter time "
        "horizon [T02] are the only signals available."
    )
    raw = reply(
        pattern=pattern,
        ranked_options=[
            {"option": OPTIONS[1], "rank": 1, "justification": "Month to month fits [T01]."},
            {"option": OPTIONS[2], "rank": 2, "justification": "No commitment at all [T02]."},
            {"option": OPTIONS[0], "rank": 3, "justification": "A fixed term works against [T02]."},
        ],
    )
    result, client = run([raw], omar, [])
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["similar_decisions"] == []
    assert payload["citable_ids"]["decisions"] == []
    assert SENTENCE_NO_SIMILAR in payload["required_sentences"]
    assert SENTENCE_NO_SIMILAR in result.pattern
    assert len(result.ranked_options) == 3


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts that an empty retrieval still ranks every option")
def test_empty_retrieval_without_the_sentence_is_rejected(omar):
    raw = reply(
        pattern="The profile points to short commitments [T01].",
        ranked_options=[
            {"option": OPTIONS[1], "rank": 1, "justification": "Fits [T01]."},
            {"option": OPTIONS[2], "rank": 2, "justification": "Fits [T02]."},
            {"option": OPTIONS[0], "rank": 3, "justification": "Fits [T02]."},
        ],
    )
    with pytest.raises(AdvisorOutputError) as error:
        run([raw], omar, [], max_attempts=1)
    assert "pattern must contain this sentence exactly" in reasons(error)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts bracket citations in the reading")
def test_empty_retrieval_rejects_any_decision_citation(omar):
    raw = reply(pattern=f"{SENTENCE_NO_SIMILAR} It resembles [SYN_OMAR_08] [T01].")
    with pytest.raises(AdvisorOutputError) as error:
        run([raw], omar, [], max_attempts=1)
    assert "unknown evidence: [SYN_OMAR_08]" in reasons(error)


def test_the_no_similar_sentence_is_also_required_for_a_quiz_only_profile():
    evidence = _evidence("SYN_QUIZ_ONLY")
    history = assess_history(evidence[0], SETTINGS)
    assert required_sentences(history, 0) == (SENTENCE_QUIZ_ONLY, SENTENCE_NO_SIMILAR)
    assert required_sentences(history, 2) == (SENTENCE_QUIZ_ONLY,)


# ================================================================ 11. quiz-only profile
def _simple_reply(pattern: str) -> str:
    return reply(
        pattern=pattern,
        tension="The quiz estimate gives only a rough view of the horizon [T02].",
        ranked_options=[
            {"option": OPTIONS[1], "rank": 1, "justification": "Short commitment fits the early signal [T01]."},
            {"option": OPTIONS[2], "rank": 2, "justification": "No commitment fits the early signal [T02]."},
            {"option": OPTIONS[0], "rank": 3, "justification": "A fixed term has less support in the early signal [T02]."},
        ],
    )


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the quiz-only sentence of the ranked reply")
def test_quiz_only_profile_must_say_so():
    evidence = _evidence("SYN_QUIZ_ONLY")
    assert assess_history(evidence[0], SETTINGS).level == "quiz_only"
    ok = _simple_reply(f"{SENTENCE_QUIZ_ONLY} {SENTENCE_NO_SIMILAR} Scores are early signals [T01].")
    result, client = run([ok], evidence, [])
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["history"]["level"] == "quiz_only"
    assert payload["required_sentences"][0] == SENTENCE_QUIZ_ONLY
    assert SENTENCE_QUIZ_ONLY in result.pattern
    assert "not an established pattern" in result.pattern

    silent = _simple_reply(f"{SENTENCE_NO_SIMILAR} Scores point to short commitments [T01].")
    with pytest.raises(AdvisorOutputError) as error:
        run([silent], evidence, [], max_attempts=1)
    assert SENTENCE_QUIZ_ONLY in reasons(error)


def test_the_sentence_is_matched_regardless_of_spacing_and_case():
    spaced = SENTENCE_QUIZ_ONLY.replace(" ", "  ").upper()
    evidence = _evidence("SYN_QUIZ_ONLY")
    raw = _simple_reply(f"{spaced} {SENTENCE_NO_SIMILAR}")
    assert run([raw], evidence, [])[0]


# ================================================================ 12. very few decisions
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_few_decisions_profile_states_the_number_of_decisions():
    evidence = _evidence("SYN_BELOW_MIN")  # three approved decisions, below t06_min_usable
    history = assess_history(evidence[0], SETTINGS)
    assert (history.level, history.decision_count) == ("few_decisions", 3)
    sentence = required_sentences(history, 2)[0]
    assert "only 3 past decisions" in sentence and "not yet an established pattern" in sentence

    ok = _simple_reply(f"{sentence} Scores are early signals [T01].")
    # similar decisions are returned here, so the no-similar sentence is not needed
    result, _ = run([ok.replace("[T01]", "[T01, SYN_OMAR_08]")], evidence, _similar("SYN_OMAR_08"))
    assert sentence in result.pattern

    silent = _simple_reply("Scores point to short commitments [T01].")
    with pytest.raises(AdvisorOutputError) as error:
        run([silent], evidence, _similar("SYN_OMAR_08"), max_attempts=1)
    assert "only 3 past decisions" in reasons(error)


def test_a_single_decision_is_worded_in_the_singular():
    evidence = _evidence("SYN_OMAR", decisions=1)
    sentence = required_sentences(assess_history(evidence[0], SETTINGS), 1)[0]
    assert "only 1 past decision," in sentence


def test_the_limit_is_the_project_t06_minimum_not_a_new_number():
    assert SETTINGS.t06_min_usable == 4
    for count, level in ((1, "few_decisions"), (3, "few_decisions"), (4, "established"), (9, "established")):
        profile, _ = _evidence("SYN_OMAR", decisions=count)
        assert assess_history(profile, SETTINGS).level == level, count
    strict = Settings(t06_min_usable=6, t06_strong_at=8)
    profile, _ = _evidence("SYN_OMAR", decisions=5)
    assert assess_history(profile, strict).level == "few_decisions"


def test_established_profile_does_not_get_a_limited_evidence_sentence(omar, omar_similar):
    history = assess_history(omar[0], SETTINGS)
    assert history.level == "established"
    assert required_sentences(history, 2) == ()
    payload = build_payload(
        context=CONTEXT, options=OPTIONS, profile=omar[0], t06=omar[1],
        similar=omar_similar, history=history,
    )
    assert payload["required_sentences"] == []


def test_empty_profile_is_reported_as_no_data():
    history = assess_history({}, SETTINGS)
    assert history.level == "no_data"
    assert "no trait scores are available" in required_sentences(history, 0)[0]


# ================================================================ 13. no invented citations
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts bracket citations in the reading")
def test_every_citation_in_a_returned_advice_was_sent(omar, omar_similar):
    result, client = run([reply()], omar, omar_similar)
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    allowed = set(payload["citable_ids"]["traits"]) | set(payload["citable_ids"]["decisions"])
    texts = [result.pattern, result.tension, *(i.justification for i in result.ranked_options)]
    cited = {
        token.strip()
        for text in texts
        for chunk in advisor._BRACKET_RE.findall(text)
        for token in advisor._TOKEN_SPLIT_RE.split(chunk)
        if token.strip()
    }
    assert cited and cited <= allowed


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts bracket citations in the reading")
def test_an_invented_citation_never_reaches_the_caller(omar, omar_similar):
    data = json.loads(reply())
    data["pattern"] += " See [SYN_OMAR_77]."
    with pytest.raises(AdvisorOutputError):
        run([json.dumps(data)], omar, omar_similar, max_attempts=1)


# ================================================================ 14. no unsupported claims about the past
@pytest.mark.parametrize(
    "claim",
    [
        "In similar past decisions the user chose cheaper rooms.",
        "Previously the user preferred short leases.",
        "Your past decisions show a preference for flexibility.",
        "History shows a steady preference for low commitments.",
        "The user has always avoided fixed terms.",
    ],
)
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: fixture carries the ranking and citations the reading drops")
def test_claims_about_past_decisions_are_rejected_when_none_were_found(omar, claim):
    raw = reply(
        pattern=f"{SENTENCE_NO_SIMILAR} Low risk tolerance [T01].",
        tension=f"{claim} The context points the other way [T02].",
        ranked_options=[
            {"option": OPTIONS[1], "rank": 1, "justification": "Fits [T01]."},
            {"option": OPTIONS[2], "rank": 2, "justification": "Fits [T02]."},
            {"option": OPTIONS[0], "rank": 3, "justification": "Fits [T02]."},
        ],
    )
    with pytest.raises(AdvisorOutputError) as error:
        run([raw], omar, [], max_attempts=1)
    assert "refers to past decisions but none were found" in reasons(error)


def test_the_required_sentence_itself_is_not_mistaken_for_a_claim(omar):
    raw = reply(
        pattern=f"{SENTENCE_NO_SIMILAR} Low risk tolerance [T01].",
        tension="The context asks for a fixed term while the horizon is short [T02].",
        ranked_options=[
            {"option": OPTIONS[1], "rank": 1, "justification": "Fits [T01]."},
            {"option": OPTIONS[2], "rank": 2, "justification": "Fits [T02]."},
            {"option": OPTIONS[0], "rank": 3, "justification": "Fits [T02]."},
        ],
    )
    assert run([raw], omar, [])[0].pattern.startswith("No similar past decisions")


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_a_decision_that_c3_did_not_return_cannot_be_used_as_an_example(omar, omar_similar):
    data = json.loads(reply())
    data["ranked_options"][2]["justification"] = "Unlike [SYN_OMAR_06] this commits for a year."
    with pytest.raises(AdvisorOutputError) as error:
        run([json.dumps(data)], omar, omar_similar, max_attempts=1)
    assert "unknown evidence: [SYN_OMAR_06]" in reasons(error)


# ================================================================ failure handling
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked, citation-bearing reading the redesign replaces")
def test_an_invalid_reply_is_retried_once_with_the_reasons(omar, omar_similar):
    bad = json.loads(reply())
    bad["tension"] = "A bad plan [T02]."
    result, client = run([json.dumps(bad), reply()], omar, omar_similar)
    assert client.call_count == 2
    retry = client.calls[1]["messages"]
    assert [m["role"] for m in retry] == ["system", "user", "assistant", "user"]
    assert "judgment language: 'bad'" in retry[-1]["content"]
    assert result.tension.startswith("Self-consistency")


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the ranked reply schema")
def test_two_invalid_replies_raise_and_nothing_is_returned(omar, omar_similar):
    data = json.loads(reply())
    data["ranked_options"].pop()
    with pytest.raises(AdvisorOutputError) as error:
        run([json.dumps(data), "not json"], omar, omar_similar)
    assert error.value.failure_type == "not_json"
    assert error.value.attempts == 2


def test_max_attempts_one_does_not_retry(omar, omar_similar):
    client = FakeChatClient(["oops", reply()])
    with pytest.raises(AdvisorOutputError):
        advise(
            client=client, context=CONTEXT, options=OPTIONS, profile=omar[0], t06=omar[1],
            similar=omar_similar, settings=SETTINGS, max_attempts=1,
        )
    assert client.call_count == 1


def test_a_client_failure_is_reported_as_api_error(omar, omar_similar):
    class Down:
        def complete(self, messages, *, temperature=None, max_tokens=None):
            raise TimeoutError("model timed out")

    with pytest.raises(AdvisorOutputError) as error:
        advise(
            client=Down(), context=CONTEXT, options=OPTIONS, profile=omar[0], t06=omar[1],
            similar=omar_similar, settings=SETTINGS,
        )
    assert error.value.failure_type == "api_error"
    assert "model timed out" in str(error.value)


@pytest.mark.parametrize(
    "options, exception",
    [
        ([], ValueError),
        (["A", "A"], ValueError),
        (["A", " A "], ValueError),
        (["A", ""], ValueError),
        (["A", 3], TypeError),
        ("A", TypeError),
    ],
)
def test_bad_options_are_refused_before_calling_the_model(omar, options, exception):
    client = FakeChatClient([reply()])
    with pytest.raises(exception):
        advise(
            client=client, context=CONTEXT, options=options, profile=omar[0], t06=omar[1],
            similar=[], settings=SETTINGS,
        )
    assert client.call_count == 0


def test_empty_context_is_refused_before_calling_the_model(omar):
    client = FakeChatClient([reply()])
    with pytest.raises(ValueError):
        advise(
            client=client, context="   ", options=OPTIONS, profile=omar[0], t06=omar[1],
            similar=[], settings=SETTINGS,
        )
    assert client.call_count == 0


def test_prompt_text_can_come_from_the_registry(omar, omar_similar):
    _, client = run([reply()], omar, omar_similar, prompt="REGISTRY PROMPT")
    assert client.calls[0]["messages"][0]["content"] == "REGISTRY PROMPT"


# ================================================================ prompt file
@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: asserts the v0.1 ranking prompt and its named rules")
def test_prompt_exists_is_draft_and_names_every_rule():
    text, digest = load_advisor_prompt()
    assert len(digest) == 64
    assert advisor.ADVISOR_PROMPT_VERSION == "v0.1"
    assert "Status: draft" in text and "Not frozen" in text
    for must_have in (
        "T06", "citable_ids", "required_sentences", "exactly once", "JSON",
        "judgment", "Never invent a citation", "Never skip an option",
    ):
        assert must_have in text, must_have
    assert not (ROOT / "prompts" / "advisor" / "registry.json").exists() or (
        '"frozen"' not in (ROOT / "prompts" / "advisor" / "registry.json").read_text(encoding="utf-8")
    )


def test_the_prompt_is_read_through_the_prompt_registry(monkeypatch):
    from decision_mirror.advisory import prompt_registry

    calls = []
    real = prompt_registry.load_prompt

    def spy(role, version=None, **kwargs):
        calls.append((role, version))
        return real(role, version, **kwargs)

    monkeypatch.setattr(advisor, "load_prompt", spy)
    text, digest = load_advisor_prompt()

    assert calls == [("advisor", advisor.ADVISOR_PROMPT_VERSION)]
    loaded = real("advisor", advisor.ADVISOR_PROMPT_VERSION)
    assert (text, digest) == (loaded.text, loaded.sha256)
    assert not loaded.placeholder and loaded.matches_registry
    assert not hasattr(advisor, "_PROMPT_PATH")  # no direct disk read any more


def test_a_placeholder_registry_entry_is_refused_by_the_advisor(tmp_path, monkeypatch):
    from decision_mirror.advisory import prompt_registry

    role_dir = tmp_path / "advisor"
    role_dir.mkdir()
    version = advisor.ADVISOR_PROMPT_VERSION
    (role_dir / f"{version}.md").write_bytes(b"placeholder text")
    entry = {
        "version": version, "file": f"{version}.md", "status": "draft", "placeholder": True,
        "sha256": prompt_registry.hashlib.sha256(b"placeholder text").hexdigest(),
    }
    (role_dir / "registry.json").write_text(
        json.dumps({"role": "advisor", "prompts": [entry]}), encoding="utf-8"
    )
    real = prompt_registry.load_prompt
    monkeypatch.setattr(
        advisor, "load_prompt",
        lambda role, version=None, **kw: real(role, version, prompts_root=tmp_path, **kw),
    )
    with pytest.raises(prompt_registry.PromptPlaceholderError):
        load_advisor_prompt()


# ================================================================ 15. no storage access
def test_advisor_module_imports_no_storage_embedder_or_network_code():
    tree = ast.parse(Path(advisor.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    forbidden = ("storage", "sqlite3", "requests", "httpx", "groq", "urllib", "socket", "sessions")
    for name in imported:
        assert not any(part in name.split(".") for part in forbidden), name
    assert "decision_mirror.retrieval.embedder" not in imported


def test_advise_takes_no_store_and_runs_no_sql():
    import inspect

    assert not {"store", "embedder", "connection"} & set(inspect.signature(advise).parameters)


@pytest.mark.xfail(strict=True, reason="P0-4 replaced in Stage 4: fixture asserts the ranked reply the reading no longer returns")
def test_running_the_advisor_changes_nothing_in_storage_and_runs_no_sql():
    store = SQLiteStore(":memory:")
    try:
        user = _user("SYN_OMAR")
        store.create_user("SYN_OMAR", "2026-12-04T00:00:00Z")
        for decision in user["decisions"]:
            store.create_session(
                user_id="SYN_OMAR",
                decision_id=decision["id"],
                session_id=f"session-{decision['id']}",
                decision_text=decision["description"],
                decision_date=decision["date"],
                approval_date=decision["date"],
                status="approved",
                advisor_top_choice=None,
                retry_flag=False,
                synthetic=True,
            )
        embedder = FakeEmbedder(dim=4096)  # large, so word-hash collisions stay rare
        # C3 is used exactly as it is: keyword store and embedder, default threshold.
        similar = find_relevant(
            "SYN_OMAR",
            "I shared a workroom to keep the recurring monthly cost manageable.",
            3,
            store=store,
            embedder=embedder,
        )
        assert similar and similar[0].decision_id == "SYN_OMAR_08"
        assert similar[0].similarity == pytest.approx(1.0)

        def snapshot():
            return (
                store.list_sessions("SYN_OMAR"),
                store.get_embeddings("SYN_OMAR", embedder.model_version),
                store.list_user_observations("SYN_OMAR"),
                store.list_quiz_responses("SYN_OMAR"),
                store.list_chat_messages("SYN_OMAR", "session-SYN_OMAR_08"),
            )

        before = snapshot()
        statements: list[str] = []
        store.connection.set_trace_callback(statements.append)
        omar = _evidence("SYN_OMAR")
        raw = reply(
            pattern="One similar decision chose a shared room for monthly cost [SYN_OMAR_08] and risk tolerance is low [T01].",
            ranked_options=[
                {"option": OPTIONS[1], "rank": 1, "justification": "Month to month fits [SYN_OMAR_08]."},
                {"option": OPTIONS[2], "rank": 2, "justification": "No commitment fits [T01]."},
                {"option": OPTIONS[0], "rank": 3, "justification": "A fixed term fits less [T02]."},
            ],
        )
        result, _ = run([raw], omar, similar)
        store.connection.set_trace_callback(None)
        assert statements == []
        assert snapshot() == before
        assert result.ranked_options[0].rank == 1
    finally:
        store.close()


def test_an_unrelated_context_gives_c3_an_empty_list_and_the_advisor_handles_it():
    store = SQLiteStore(":memory:")
    try:
        user = _user("SYN_OMAR")
        store.create_user("SYN_OMAR", "2026-12-04T00:00:00Z")
        for decision in user["decisions"]:
            store.create_session(
                user_id="SYN_OMAR", decision_id=decision["id"],
                session_id=f"session-{decision['id']}", decision_text=decision["description"],
                decision_date=decision["date"], approval_date=decision["date"],
                status="approved", advisor_top_choice=None, retry_flag=False,
                synthetic=True,
            )
        similar = find_relevant(
            "SYN_OMAR", "zebra giraffe okapi", 3, store=store, embedder=FakeEmbedder(dim=4096)
        )
        assert similar == []
        raw = reply(
            pattern=f"{SENTENCE_NO_SIMILAR} Risk tolerance is low [T01].",
            ranked_options=[
                {"option": OPTIONS[1], "rank": 1, "justification": "Fits [T01]."},
                {"option": OPTIONS[2], "rank": 2, "justification": "Fits [T02]."},
                {"option": OPTIONS[0], "rank": 3, "justification": "Fits [T02]."},
            ],
        )
        result, _ = run([raw], _evidence("SYN_OMAR"), similar)
        assert SENTENCE_NO_SIMILAR in result.pattern
    finally:
        store.close()


def test_the_advice_can_be_serialised_with_the_existing_response_schema(omar, omar_similar):
    result, _ = run([reply()], omar, omar_similar)
    again = AdviceResponse.model_validate(result.model_dump())
    assert again == result

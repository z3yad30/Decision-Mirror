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
    AdvisorOutputError,
    advise,
    assess_history,
    build_payload,
    load_advisor_prompt,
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
             decisions=("SYN_OMAR_08", "SYN_OMAR_01"), required=(), options=OPTIONS,
             person_words=(), session_text=(), reading=None):
    """Check a reply against a payload holding the evidence those ids name."""
    payload = {
        "tendencies": [
            {"id": "TD1", "sentence": "leans toward avoiding risk",
             "evidence": "adequate", "supporting_quotes": []}
        ],
        "stability": {"T02": "stable"},
        "similar_decisions": [
            {"id": f"D{index}", "date": "2025-09-11",
             "text": "I shared a workroom to keep the recurring monthly cost manageable."}
            for index, _ in enumerate(decisions, start=1)
        ],
        "session_evidence": [{"id": "E1", "text": CONTEXT}],
    }
    return validate_advice(
        raw,
        options=options,
        payload=payload,
        person_words=person_words,
        session_text=session_text or [CONTEXT, *options],
        reading=reading,
    )


def reading(**overrides) -> str:
    """A valid reading for OPTIONS: two short paragraphs, no ranking."""
    data = {
        "pattern": (
            "The choice sets the monthly cost against how long you stay.\n\n"
            "The two paths pull in different directions."
        ),
        "tension": "Which cost matters more is what the decision rests on.",
    }
    data.update(overrides)
    return json.dumps(data)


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
def test_a_reading_comes_back_as_the_advice_schema(omar, omar_similar):
    """Stage 4: the advisor writes the reading; the Ranker ranks (4B.1)."""
    result, client = run([reading()], omar, omar_similar)
    assert isinstance(result, AdviceResponse)
    assert result.options == OPTIONS
    assert result.pattern.strip() and result.tension.strip()
    # A reading carries no ranking of its own, and says so.
    assert result.ranked_options == []
    assert result.ranking_status == "failed"
    assert client.call_count == 1


def test_role_sends_the_prompt_and_only_the_evidence(omar, omar_similar):
    """Stage 4.1: the payload is the whitelisted evidence and nothing else."""
    _, client = run([reading()], omar, omar_similar)
    system, user = client.calls[0]["messages"]
    assert system["role"] == "system" and system["content"] == load_advisor_prompt()[0]
    payload = json.loads(user["content"])
    assert set(payload) == {
        "context",
        "options",
        "chat",
        "history",
        "tendencies",
        "stability",
        "similar_decisions",
        "session_evidence",
        "candidate_condition",
        "candidate_raised_option",
    }
    assert payload["options"] == OPTIONS
    assert payload["context"] == CONTEXT
    assert client.calls[0]["temperature"] == 0.0
    assert "user_id" not in user["content"] and "SYN_OMAR\"" not in user["content"]


# ================================================================ 2. every option exactly once


# ================================================================ 3. skipped option

# ================================================================ 4. duplicated option



# ================================================================ 5. unknown trait citation




# ================================================================ 6. unknown decision citation



# ================================================================ 7. judgment language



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
@pytest.mark.parametrize("field", ["pattern", "tension"])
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







# ================================================================ 11. quiz-only profile
def clean_reply(**overrides) -> str:
    """A reply in the current register: two paragraphs, no ranking, no citations."""
    data = {
        "pattern": (
            "You described a workroom choice that keeps the monthly cost steady.\n\n"
            "What is still open is how much commitment you are willing to carry."
        ),
        "tension": (
            "The two paths pull in different directions, and the choice rests on "
            "how long you want to stay."
        ),
    }
    data.update(overrides)
    return json.dumps(data)


def _simple_reply(pattern: str) -> str:
    return clean_reply(
        pattern=pattern,
        tension="The quiz estimate gives only a rough view of the horizon.",
    )







def test_the_limit_is_the_project_t06_minimum_not_a_new_number():
    assert SETTINGS.t06_min_usable == 4
    for count, level in ((1, "few_decisions"), (3, "few_decisions"), (4, "established"), (9, "established")):
        profile, _ = _evidence("SYN_OMAR", decisions=count)
        assert assess_history(profile, SETTINGS).level == level, count
    strict = Settings(t06_min_usable=6, t06_strong_at=8)
    profile, _ = _evidence("SYN_OMAR", decisions=5)
    assert assess_history(profile, strict).level == "few_decisions"





# ================================================================ 13. no invented citations

def test_an_invented_citation_never_reaches_the_caller(omar, omar_similar):
    data = json.loads(reply())
    data["pattern"] += " See [SYN_OMAR_77]."
    with pytest.raises(AdvisorOutputError):
        run([json.dumps(data)], omar, omar_similar, max_attempts=1)


# ================================================================ 14. no unsupported claims about the past




# ================================================================ failure handling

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
    _, client = run([clean_reply()], omar, omar_similar, prompt="REGISTRY PROMPT")
    assert client.calls[0]["messages"][0]["content"] == "REGISTRY PROMPT"


# ================================================================ prompt file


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
        raw = clean_reply()
        result, _ = run([raw], _evidence("SYN_OMAR"), similar)
        # No similar decision was found, and the reading says nothing about one.
        assert "past decision" not in result.pattern.lower()
    finally:
        store.close()


def test_the_advice_can_be_serialised_with_the_existing_response_schema(omar, omar_similar):
    result, _ = run([clean_reply()], omar, omar_similar)
    again = AdviceResponse.model_validate(result.model_dump())
    assert again == result

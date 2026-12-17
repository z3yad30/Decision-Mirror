"""G2: the synthetic Omar journey through the real roles without network access."""

import json
import socket
from datetime import datetime, timezone

import pytest

from decision_mirror.advisory.describer import describe
from decision_mirror.app import schemas, services
from decision_mirror.app.runtime import DEFAULT_EXTRACTION_PROMPT, Runtime
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import SessionStatus
from decision_mirror.common.synthetic import build_synthetic_users
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.extraction.prompt_loader import load_prompt
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.retrieval.retrieval import find_relevant
from decision_mirror.storage.sqlite_store import SQLiteStore

NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
OMAR = "SYN_OMAR"
REFERENCE_IDS = {"SYN_OMAR_01", "SYN_OMAR_08"}
CONTEXT = (
    "I need a smaller workshop room and am comparing lease terms. "
    "I could share a workroom to keep the recurring monthly cost manageable."
)
OPTIONS = ["Lease a smaller workshop", "Share a workroom"]
QUESTION = "What matters most to you about the new space?"
ANSWERS = [
    "I want to keep the recurring monthly cost manageable.",
    "I would choose the shared workroom so I can keep the monthly cost predictable.",
]


def _advisor_reply(messages):
    del messages
    return json.dumps({
        "pattern": "The context describes a trade-off.\n\nWhich side matters more is still open.",
        "tension": "A private workshop offers space, while sharing keeps costs down.",
    })


def _ranker_reply(messages):
    """A ranking for the evidence this call was sent (Stage 4.3)."""
    from tests.ranker_support import ranking_reply

    return ranking_reply(messages)


def _describer_reply(messages):
    payload = json.loads(
        next(
            m["content"]
            for m in reversed(messages)
            if m.get("role") == "user" and m["content"].lstrip().startswith("{")
        )
    )
    risk = next(trait for trait in payload["traits"] if trait["trait_id"] == "T01")
    return json.dumps({
        "description": f"Risk tolerance is estimated at {risk['score']:.2f}. This is tentative.",
    })


@pytest.fixture
def offline_store(tmp_path, monkeypatch):
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append(True)
        raise AssertionError("Gate 2 must not attempt network access")

    for method in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, method, blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)

    # Runtime.apply binds module-level services. Restore earlier bindings when
    # the test exits so other tests cannot accidentally use this closed store.
    for name in ("_profile_store", "_approval_pipeline", "_elicitation",
                 "_advisor", "_find_relevant", "_clock", "_settings"):
        monkeypatch.setattr(services, name, getattr(services, name))
    store = SQLiteStore(str(tmp_path / "gate2.db"))
    try:
        yield store
    finally:
        store.close()
        assert not attempts, "Gate 2 attempted network access"


def _approve_reference_history(store):
    omar = next(user for user in build_synthetic_users() if user["user_id"] == OMAR)
    for decision in omar["decisions"]:
        if decision["id"] not in REFERENCE_IDS:
            continue
        decision_id = decision["id"]
        session_id = f"session-{decision_id}"
        # Seed pending inputs, not final scores, observations or embeddings.
        store.create_session(
            user_id=OMAR,
            decision_id=decision_id,
            session_id=session_id,
            decision_text=decision["description"],
            context_paragraph=decision["description"],
            decision_date=decision["date"],
            status=SessionStatus.PENDING.value,
            approval_date=None,
            advisor_top_choice=None,
            retry_flag=False,
            synthetic=decision["synthetic"],
        )
        assert services.approve(OMAR, session_id, schemas.ApproveRequest()).status == (
            SessionStatus.APPROVED
        )


def _payload(client, index):
    return json.loads(client.calls[index]["messages"][1]["content"])


def _risk_trait(profile):
    return next(trait for trait in profile.traits if trait.trait_id == "T01")


def test_gate2_omar_roles_pipeline(offline_store):
    store = offline_store
    option_questions = [
        json.dumps({"action": "ask", "question": f"What draws you to {option}?"})
        for option in OPTIONS
    ]
    client = FakeChatClient([
        json.dumps({"action": "ask", "question": QUESTION}),
        *option_questions,
        json.dumps({"action": "ready", "reply": "That is enough for me. Give me a moment and I will put it together."}),
        _advisor_reply,
        _ranker_reply,
        json.dumps({"quotes": ANSWERS, "options": OPTIONS}),
        _describer_reply,
    ])
    extraction = MockClient()
    embedder = FakeEmbedder()
    settings = Settings()
    version = DEFAULT_EXTRACTION_PROMPT
    prompt, digest = load_prompt(version)
    Runtime(
        chat_client=client, extraction_client=extraction, embedder=embedder,
        prompt=prompt, prompt_version=version, prompt_sha256=digest,
        model_version="fake-gate2", settings=settings, clock=lambda: NOW,
    ).apply(store)
    store.create_user(OMAR, NOW.isoformat())
    quiz = services.get_quiz(OMAR)
    answers = {q.question_id: q.options[0].option_id for q in quiz.questions}
    submitted = services.submit_quiz(OMAR, schemas.QuizSubmissionRequest(answers=answers))
    quiz_risk = _risk_trait(services.get_profile(OMAR))
    assert len(submitted.observations) == len(quiz.questions)
    assert quiz_risk.score is not None and quiz_risk.confidence is None

    _approve_reference_history(store)
    assert {call["decision_id"] for call in extraction.captured_requests} == REFERENCE_IDS
    assert len(extraction.captured_requests) == 2
    # Check vectors before retrieval, which can backfill a missing embedding.
    assert {e.decision_id for e in store.get_embeddings(OMAR, embedder.model_version)} == (
        REFERENCE_IDS
    )
    before = _risk_trait(services.get_profile(OMAR))
    assert before.n_observations_used == quiz_risk.n_observations_used + 2

    session = services.open_session(OMAR, schemas.OpenSessionRequest(
        name="Omar: workshop lease", context_paragraph=CONTEXT, options=OPTIONS,
    ))
    relevant = find_relevant(OMAR, CONTEXT, 3, store=store, embedder=embedder)
    returned_ids = [match.decision_id for match in relevant]
    assert len(relevant) == 2 and set(returned_ids) == REFERENCE_IDS
    assert relevant[0].similarity > relevant[1].similarity
    assert all(match.traits and match.text for match in relevant)

    first, second = [
        services.send_message(OMAR, session.session_id, schemas.SendMessageRequest(message=text))
        for text in ANSWERS
    ]
    assert first.assistant_message.text == QUESTION and not first.ready_to_consolidate
    # Elicitation v0.5 asks about every listed option before it closes.
    rounds = [first]
    while not rounds[-1].ready_to_consolidate and len(rounds) < 8:
        rounds.append(
            services.send_message(
                OMAR, session.session_id, schemas.SendMessageRequest(message=ANSWERS[0])
            )
        )
    second = rounds[-1]
    assert second.ready_to_consolidate
    assert _payload(client, 0)["mode"] == _payload(client, 1)["mode"] == "next_turn"
    user_turns = [
        m.text
        for m in services.get_session(OMAR, session.session_id).saved_chat
        if m.role == "user"
    ]
    # Elicitation v0.5 keeps asking until every option is covered, so the
    # person's answers repeat; the first round is the scripted one.
    assert user_turns[: len(ANSWERS)] == ANSWERS
    assert set(user_turns) == set(ANSWERS)
    assert store.get_extraction_result(OMAR, session.decision_id) is None

    advice = services.get_advice(OMAR, session.session_id)
    advisor_input = next(
        _payload(client, index)
        for index in range(len(client.calls))
        if "history" in _payload(client, index)
    )
    assert advisor_input["history"] == {"level": "few_decisions"}
    # Retrieval for a reading asks with the context and this session's answers
    # (4.4), so the matches are this user's own approved decisions.
    assert advisor_input["similar_decisions"]
    assert all(
        item["id"].startswith("D") for item in advisor_input["similar_decisions"]
    )
    assert advice.pattern.strip() and advice.tension.strip()
    # The Ranker ranks the same evidence the reading was built from (4.3).
    assert [(item.rank, item.option) for item in advice.ranked_options] == [
        (1, OPTIONS[0]), (2, OPTIONS[1]),
    ]
    ranker_input = next(
        _payload(client, index)
        for index in range(len(client.calls))
        if "session_evidence" in _payload(client, index)
        and "chat" not in _payload(client, index)
    )
    assert "chat" not in ranker_input
    assert advice.ranking_status == "ranked"
    assert len(extraction.captured_requests) == 2  # advice did not trigger extraction

    approved = services.approve(OMAR, session.session_id, schemas.ApproveRequest())
    assert approved.status == SessionStatus.APPROVED and approved.approval_date == NOW
    assert any(
        _payload(client, index).get("mode") == "consolidate"
        for index in range(len(client.calls))
    )
    decision = store.get_session(OMAR, session.decision_id)
    assert decision.decision_text == " ".join(ANSWERS)
    assert not decision.retry_flag
    assert len(extraction.captured_requests) == 3
    assert extraction.captured_requests[-1]["decision_text"] == decision.decision_text
    result = store.get_extraction_result(OMAR, session.decision_id)
    assert result is not None and result.extraction_status == "success"
    assert result.validation.schema_valid and result.validation.semantic_valid
    assert (result.prompt_version, result.prompt_sha256, result.model_version) == (
        version, digest, "fake-gate2",
    )
    risk = next(trait for trait in result.traits if trait.trait_id == "T01")
    assert risk.evidence == [decision.decision_text]

    profile = services.get_profile(OMAR)
    after = _risk_trait(profile)
    assert after.n_observations_used == before.n_observations_used + 1
    assert after.confidence > before.confidence
    # The service adds the new 0.5-confidence, 0.5-score observation to the
    # old weighted score. Recover the old weight from confidence = W/(W+k).
    old_weight = settings.confidence_k * before.confidence / (1 - before.confidence)
    assert after.score == pytest.approx((before.score * old_weight + 0.25) / (old_weight + 0.5))

    # C6 is a real role but not wired into get_profile on main. Run it against
    # that service's actual updated output, using the very same fake chat client.
    description = describe(client, profile.traits)
    assert description.used_model
    assert f"{after.score:.2f}" in description.text
    describer_input = next(
        _payload(client, index)
        for index in range(len(client.calls))
        if set(_payload(client, index)) == {"traits"}
    )
    assert set(describer_input) == {"traits"}
    described_risk = next(trait for trait in describer_input["traits"] if trait["trait_id"] == "T01")
    assert described_risk["score"] == round(after.score, 2)
    assert described_risk["confidence"] == round(after.confidence, 2)
    # Two more than the old six: Elicitation v0.5 asks about each of the two
    # listed options before it closes.
    assert client.call_count == 8

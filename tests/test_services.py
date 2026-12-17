"""D1: one or more tests per service function. Fake clients only; user-scoped."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from decision_mirror.app import auth, services
from decision_mirror.app.roles import (
    ChatElicitation,
    ElicitationTurn,
    RetrievalFinder,
)
CLOSING = "That is enough for me. Give me a moment and I will put it together."

from decision_mirror.app.schemas import (
    ApproveRequest,
    DeleteAccountRequest,
    OpenSessionRequest,
    QuizSubmissionRequest,
    RejectRequest,
    SendMessageRequest,
)
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.common.models import SessionStatus
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.quiz.content import load_quiz
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.retrieval.retrieval import RelevantDecision
from decision_mirror.sessions.approval import ApprovalPipeline
from decision_mirror.sessions.state import InvalidTransition

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
OPEN = OpenSessionRequest(
    name="Job offer",
    context_paragraph="I was offered a new role with a smaller team.",
    options=["Accept", "Decline"],
)


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "services.db"))
    auth.clear_store_cache()
    store = auth.get_store()
    clock = Clock()
    client = MockClient()
    pipeline = ApprovalPipeline(
        store=store,
        client=client,
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        embedder=FakeEmbedder(dim=8),
        settings=Settings(),
        clock=clock,
    )
    services.configure_store(store)
    services.configure_services(approval_pipeline=pipeline, clock=clock)
    yield type("Env", (), {"store": store, "clock": clock, "client": client})
    services.configure_services()
    auth.clear_store_cache()


def make_user(email="a@example.com"):
    return services.register(email, PASSWORD, True).user_id


def make_session(user_id, request=OPEN):
    return services.open_session(user_id, request)


# ---------------------------------------------------------------- auth


def test_register_creates_account_and_requires_privacy_notice(env):
    response = services.register("New@Example.com", PASSWORD, True)
    assert response.user_id and response.access_token
    assert env.store.user_exists(response.user_id)
    with pytest.raises(ValueError):
        services.register("other@example.com", PASSWORD, False)
    with pytest.raises(ValueError):
        services.register("new@example.com", PASSWORD, True)  # duplicate


def test_login_returns_session_for_registered_user(env):
    user_id = make_user()
    assert services.login("a@example.com", PASSWORD).user_id == user_id
    with pytest.raises(PermissionError):
        services.login("a@example.com", "wrong-password")


# ---------------------------------------------------------------- quiz


def test_get_quiz_returns_safe_questions_for_known_user_only(env):
    user_id = make_user()
    quiz = services.get_quiz(user_id)
    assert len(quiz.questions) == len(load_quiz())
    assert set(quiz.questions[0].model_dump()) == {
        "question_id", "scenario", "options"
    }
    with pytest.raises(services.NotFoundError):
        services.get_quiz("missing-user")


def test_submit_quiz_saves_observations_only_for_this_user(env):
    user_id, other = make_user(), make_user("b@example.com")
    questions = load_quiz()[:3]
    answers = {q["question_id"]: q["options"][0]["option_id"] for q in questions}

    result = services.submit_quiz(user_id, QuizSubmissionRequest(answers=answers))

    assert len(result.observations) == 3
    assert len(env.store.list_user_observations(user_id)) == 3
    assert env.store.list_user_observations(other) == []
    assert len(env.store.list_quiz_responses(user_id)) == 3


def test_submit_quiz_rejects_bad_empty_and_repeat_submissions(env):
    user_id = make_user()
    question = load_quiz()[0]
    with pytest.raises(ValueError):
        services.submit_quiz(user_id, QuizSubmissionRequest(answers={}))
    with pytest.raises(ValueError):
        services.submit_quiz(
            user_id, QuizSubmissionRequest(answers={question["question_id"]: "ZZ"})
        )
    assert env.store.list_user_observations(user_id) == []

    good = {question["question_id"]: question["options"][0]["option_id"]}
    services.submit_quiz(user_id, QuizSubmissionRequest(answers=good))
    with pytest.raises(services.ConflictError):
        services.submit_quiz(user_id, QuizSubmissionRequest(answers=good))
    assert len(env.store.list_user_observations(user_id)) == 1


# ------------------------------------------------------------- sessions


def test_open_session_creates_pending_session_for_user(env):
    user_id = make_user()
    detail = make_session(user_id)
    assert detail.status == SessionStatus.PENDING
    assert detail.options == ["Accept", "Decline"]
    assert detail.saved_chat == []
    assert detail.reminder_due is False
    assert detail.decision_date == NOW


@pytest.mark.parametrize(
    "request_",
    [
        OpenSessionRequest(context_paragraph="  ", options=["A", "B"]),
        OpenSessionRequest(context_paragraph="Context", options=[]),
        OpenSessionRequest(context_paragraph="Context", options=["A", "A"]),
        OpenSessionRequest(context_paragraph="Context", options=["A", " "]),
    ],
)
def test_open_session_validates_input(env, request_):
    user_id = make_user()
    with pytest.raises(ValueError):
        services.open_session(user_id, request_)
    assert services.list_sessions(user_id).sessions == []


def test_open_conversation_starts_with_the_assistant_and_is_idempotent(env):
    user_id = make_user()
    session = make_session(user_id)
    assert session.saved_chat == []

    opened = services.open_conversation(user_id, session.session_id)
    assert [message.role for message in opened.saved_chat] == ["system"]
    assert opened.saved_chat[0].text.strip()

    again = services.open_conversation(user_id, session.session_id)
    assert [message.text for message in again.saved_chat] == [
        message.text for message in opened.saved_chat
    ]


def test_open_conversation_asks_the_elicitation_role_for_the_first_turn(env):
    user_id = make_user()
    session = make_session(user_id)

    class Opening:
        def next_turn(self, session, messages):
            assert messages == []
            return ElicitationTurn(
                text="What matters most to you here?", ready_to_consolidate=False
            )

        def consolidate(self, session, messages):
            raise AssertionError("consolidate must not run")

    services.configure_services(
        approval_pipeline=services._approval_pipeline,
        elicitation=Opening(),
        clock=env.clock,
    )
    detail = services.open_conversation(user_id, session.session_id)
    assert [(message.role, message.text) for message in detail.saved_chat] == [
        ("system", "What matters most to you here?")
    ]


def test_open_conversation_role_failure_is_retryable_and_saves_nothing(env):
    class Failing:
        def next_turn(self, session, messages):
            raise TimeoutError("model down")

    user_id = make_user()
    session = make_session(user_id)
    services.configure_services(
        approval_pipeline=services._approval_pipeline,
        elicitation=Failing(),
        clock=env.clock,
    )
    with pytest.raises(services.RoleUnavailableError):
        services.open_conversation(user_id, session.session_id)
    assert services.get_session(user_id, session.session_id).saved_chat == []


def test_open_conversation_is_user_scoped_and_only_for_pending_sessions(env):
    owner, other = make_user(), make_user("b@example.com")
    session = make_session(owner)

    with pytest.raises(services.NotFoundError):
        services.open_conversation(other, session.session_id)
    assert services.get_session(owner, session.session_id).saved_chat == []

    services.reject(owner, session.session_id, RejectRequest())
    with pytest.raises(services.ConflictError):
        services.open_conversation(owner, session.session_id)


def test_get_session_is_user_scoped(env):
    owner, other = make_user(), make_user("b@example.com")
    session = make_session(owner)
    assert services.get_session(owner, session.session_id).session_id == session.session_id
    with pytest.raises(services.NotFoundError):
        services.get_session(other, session.session_id)
    with pytest.raises(services.NotFoundError):
        services.get_session(owner, "unknown")


def test_send_message_saves_both_messages_in_order(env):
    user_id = make_user()
    session = make_session(user_id)
    request = SendMessageRequest(message="I want more time with my family.")

    first = services.send_message(user_id, session.session_id, request)
    second = services.send_message(user_id, session.session_id, request)

    assert first.user_message.role == "user"
    assert first.assistant_message.role == "system"
    assert first.ready_to_consolidate is False
    assert first.user_message.created_at <= first.assistant_message.created_at
    chat = services.get_session(user_id, session.session_id).saved_chat
    assert [m.role for m in chat] == ["user", "system", "user", "system"]
    assert chat[2].created_at >= chat[1].created_at
    assert second.assistant_message.created_at == chat[3].created_at


def test_send_message_becomes_ready_after_enough_messages(env):
    user_id = make_user()
    session = make_session(user_id)
    request = SendMessageRequest(message="More detail.")
    results = [
        services.send_message(user_id, session.session_id, request)
        for _ in range(3)
    ]
    assert [r.ready_to_consolidate for r in results] == [False, False, True]


def test_send_message_is_user_scoped_and_only_for_pending(env):
    owner, other = make_user(), make_user("b@example.com")
    session = make_session(owner)
    request = SendMessageRequest(message="Hello")
    with pytest.raises(services.NotFoundError):
        services.send_message(other, session.session_id, request)
    assert services.get_session(owner, session.session_id).saved_chat == []

    with pytest.raises(ValueError):
        services.send_message(
            owner, session.session_id, SendMessageRequest(message="   ")
        )
    services.reject(owner, session.session_id, RejectRequest())
    with pytest.raises(services.ConflictError):
        services.send_message(owner, session.session_id, request)


def test_send_message_role_failure_is_retryable_and_saves_nothing(env):
    class Failing:
        def next_turn(self, session, messages):
            raise TimeoutError("model down")

    user_id = make_user()
    session = make_session(user_id)
    services.configure_services(
        approval_pipeline=services._approval_pipeline,
        elicitation=Failing(),
        clock=env.clock,
    )
    with pytest.raises(services.RoleUnavailableError):
        services.send_message(
            user_id, session.session_id, SendMessageRequest(message="Hi")
        )
    assert services.get_session(user_id, session.session_id).saved_chat == []

    class Working:
        def next_turn(self, session, messages):
            return ElicitationTurn(text="Tell me more.", ready_to_consolidate=True)

    services.configure_services(
        approval_pipeline=services._approval_pipeline,
        elicitation=Working(),
        clock=env.clock,
    )
    result = services.send_message(
        user_id, session.session_id, SendMessageRequest(message="Hi")
    )
    assert result.assistant_message.text == "Tell me more."
    assert len(services.get_session(user_id, session.session_id).saved_chat) == 2


def test_get_advice_ranks_every_option_and_is_user_scoped(env):
    owner, other = make_user(), make_user("b@example.com")
    session = make_session(owner)

    advice = services.get_advice(owner, session.session_id)

    assert advice.options == ["Accept", "Decline"]
    # A reading describes the pattern and the tension; the stub ranks nothing.
    assert advice.ranked_options == []
    assert advice.pattern and advice.tension
    with pytest.raises(services.NotFoundError):
        services.get_advice(other, session.session_id)


def test_get_advice_only_passes_the_users_own_decisions_to_the_advisor(env):
    seen = {}

    class Spy:
        def advise(self, session, profile, relevant):
            seen["relevant"] = relevant
            seen["profile"] = profile
            return services.StubAdvisor().advise(session, profile, relevant)

    def leaky_find_relevant(user_id, context, k):
        # Returns another user's decision and a pending one; both must be dropped.
        leaked = env.store.list_sessions(other)[0]
        return [
            RelevantDecision(
                leaked.decision_id, NOW, leaked.decision_text, (), 0.9
            ),
            RelevantDecision(pending.decision_id, NOW, "pending", (), 0.8),
        ]

    owner, other = make_user(), make_user("b@example.com")
    other_session = make_session(other)
    services.approve(other, other_session.session_id, ApproveRequest())
    pending = make_session(owner)
    session = pending
    services.configure_services(
        approval_pipeline=services._approval_pipeline,
        advisor=Spy(),
        find_relevant=leaky_find_relevant,
        clock=env.clock,
    )

    services.get_advice(owner, session.session_id)

    assert seen["relevant"] == []


def test_default_find_relevant_stub_is_user_scoped(env):
    owner, other = make_user(), make_user("b@example.com")
    services.approve(
        other, make_session(other).session_id, ApproveRequest()
    )
    mine = make_session(owner)
    services.approve(owner, mine.session_id, ApproveRequest())

    found = services._default_find_relevant(owner, "anything", 5)

    assert [item.decision_id for item in found] == [mine.decision_id]
    assert found[0].text == mine.decision_text
    assert found[0].date == mine.decision_date
    assert all(trait.trait_id.startswith("T0") for trait in found[0].traits)


def test_approve_runs_pipeline_and_sets_approval_date(env):
    user_id = make_user()
    session = make_session(user_id)
    env.clock.now = NOW + timedelta(hours=1)

    response = services.approve(user_id, session.session_id, ApproveRequest())

    assert response.status == SessionStatus.APPROVED
    assert response.approval_date == NOW + timedelta(hours=1)
    assert len(env.client.captured_requests) == 1
    assert len(env.store.get_embeddings(user_id, "fake-v1")) == 1
    assert len(env.store.list_user_observations(user_id)) == 6
    services.approve(user_id, session.session_id, ApproveRequest())  # safe twice
    assert len(env.client.captured_requests) == 1


def test_approve_is_user_scoped_and_rejected_cannot_be_approved(env):
    owner, other = make_user(), make_user("b@example.com")
    session = make_session(owner)
    with pytest.raises(services.NotFoundError):
        services.approve(other, session.session_id, ApproveRequest())
    assert env.client.captured_requests == []

    services.reject(owner, session.session_id, RejectRequest())
    with pytest.raises(InvalidTransition):
        services.approve(owner, session.session_id, ApproveRequest())


def test_approve_keeps_session_approved_when_extraction_fails(env):
    user_id = make_user()
    session = make_session(user_id)
    services.configure_services(
        approval_pipeline=ApprovalPipeline(
            store=env.store,
            client=MockClient(mode="malformed"),
            prompt="p",
            prompt_version="2.0",
            prompt_sha256="a" * 64,
            model_version="test-model",
            embedder=FakeEmbedder(dim=8),
            settings=Settings(),
            clock=env.clock,
        ),
        clock=env.clock,
    )

    response = services.approve(user_id, session.session_id, ApproveRequest())

    assert response.status == SessionStatus.APPROVED
    assert env.store.list_user_observations(user_id) == []
    assert env.store.get_session(user_id, session.decision_id).retry_flag is True


def test_approve_requires_a_configured_pipeline(env):
    user_id = make_user()
    session = make_session(user_id)
    services.configure_services(clock=env.clock)
    with pytest.raises(RuntimeError, match="configure_services"):
        services.approve(user_id, session.session_id, ApproveRequest())


def test_reject_marks_session_rejected_without_side_effects(env):
    owner, other = make_user(), make_user("b@example.com")
    session = make_session(owner)
    with pytest.raises(services.NotFoundError):
        services.reject(other, session.session_id, RejectRequest())

    response = services.reject(owner, session.session_id, RejectRequest())

    assert response.status == SessionStatus.REJECTED
    assert response.approval_date is None
    assert env.client.captured_requests == []
    with pytest.raises(InvalidTransition):
        services.reject(owner, session.session_id, RejectRequest())


def test_list_sessions_returns_only_own_sessions_newest_first(env):
    owner, other = make_user(), make_user("b@example.com")
    first = make_session(owner)
    env.clock.now = NOW + timedelta(minutes=5)
    second = make_session(owner)
    make_session(other)

    listed = services.list_sessions(owner).sessions

    assert [s.session_id for s in listed] == [second.session_id, first.session_id]
    assert services.list_sessions(other).sessions[0].session_id not in {
        first.session_id, second.session_id
    }


def test_pending_session_older_than_seven_days_gets_reminder(env):
    user_id = make_user()
    session = make_session(user_id)
    env.clock.now = NOW + timedelta(days=7)
    assert services.list_sessions(user_id).sessions[0].reminder_due is True
    assert services.get_session(user_id, session.session_id).reminder_due is True

    services.reject(user_id, session.session_id, RejectRequest())
    assert services.list_sessions(user_id).sessions[0].reminder_due is False


# --------------------------------------------------------------- history


def test_get_history_returns_own_approved_observations_in_period(env):
    owner, other = make_user(), make_user("b@example.com")
    old = make_session(owner)
    services.approve(owner, old.session_id, ApproveRequest())
    env.clock.now = NOW + timedelta(days=60)
    recent = make_session(owner)
    services.approve(owner, recent.session_id, ApproveRequest())
    pending = make_session(owner)
    services.approve(other, make_session(other).session_id, ApproveRequest())

    everything = services.get_history(owner, "all")
    last_30 = services.get_history(owner, "30d")
    last_90 = services.get_history(owner, "90d")

    assert everything.period == "all"
    assert {e.decision_id for e in everything.entries} == {
        old.decision_id, recent.decision_id
    }
    assert len(everything.entries) == 12
    assert {e.decision_id for e in last_30.entries} == {recent.decision_id}
    assert len(last_90.entries) == 12
    assert pending.decision_id not in {e.decision_id for e in everything.entries}
    assert [e.observed_at for e in everything.entries] == sorted(
        e.observed_at for e in everything.entries
    )


def test_history_uses_decision_date_not_approval_date(env):
    user_id = make_user()
    session = make_session(user_id)  # decided on day 0
    env.clock.now = NOW + timedelta(days=40)  # approved on day 40
    services.approve(user_id, session.session_id, ApproveRequest())

    stored = env.store.get_session(user_id, session.decision_id)
    assert stored.approval_date == NOW + timedelta(days=40)

    everything = services.get_history(user_id, "all")
    assert len(everything.entries) == 6
    assert {e.observed_at for e in everything.entries} == {stored.decision_date}
    assert stored.decision_date == NOW

    # Day 0 is 40 days old, so it is outside 30d even though it was approved today.
    assert services.get_history(user_id, "30d").entries == []
    assert len(services.get_history(user_id, "90d").entries) == 6


# --------------------------------------------------------------- profile


def test_get_profile_still_works_through_the_services_hook(env):
    user_id = make_user()
    session = make_session(user_id)
    services.approve(user_id, session.session_id, ApproveRequest())
    profile = services.get_profile(user_id)
    assert [t.trait_id for t in profile.traits] == [f"T0{i}" for i in range(1, 7)]


# ---------------------------------------------------------------- delete


def test_delete_account_removes_user_data_and_vectors(env):
    victim, bystander = make_user(), make_user("b@example.com")
    for user in (victim, bystander):
        session = make_session(user)
        services.send_message(
            user, session.session_id, SendMessageRequest(message="Hello")
        )
        services.approve(user, session.session_id, ApproveRequest())
    token = services.login("a@example.com", PASSWORD).access_token

    def count(table, user):
        return env.store.connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (user,)
        ).fetchone()[0]

    assert count("decision_embeddings", victim) == 1

    response = services.delete_account(victim, DeleteAccountRequest(confirm=True))

    assert response.deleted is True
    for table in (
        "users", "sessions", "chat_messages", "observations",
        "extraction_results", "decision_embeddings", "auth_sessions",
    ):
        assert count(table, victim) == 0, table
    assert env.store.get_auth_session_user(token, NOW.isoformat()) is None
    assert count("decision_embeddings", bystander) == 1
    assert count("observations", bystander) == 6
    with pytest.raises(services.NotFoundError):
        services.delete_account(victim, DeleteAccountRequest(confirm=True))


def test_delete_account_requires_confirmation(env):
    user_id = make_user()
    with pytest.raises(ValueError):
        services.delete_account(user_id, DeleteAccountRequest(confirm=False))
    assert env.store.user_exists(user_id)


def test_every_service_rejects_an_unknown_user(env):
    ghost = "ghost"
    calls = [
        lambda: services.get_quiz(ghost),
        lambda: services.submit_quiz(ghost, QuizSubmissionRequest(answers={"x": "y"})),
        lambda: services.open_session(ghost, OPEN),
        lambda: services.get_session(ghost, "s"),
        lambda: services.send_message(ghost, "s", SendMessageRequest(message="m")),
        lambda: services.get_advice(ghost, "s"),
        lambda: services.approve(ghost, "s", ApproveRequest()),
        lambda: services.reject(ghost, "s", RejectRequest()),
        lambda: services.list_sessions(ghost),
        lambda: services.get_history(ghost, "all"),
        lambda: services.delete_account(ghost, DeleteAccountRequest(confirm=True)),
    ]
    for call in calls:
        with pytest.raises(services.NotFoundError):
            call()


# ----------------------------------------- real Elicitation (C4) adapter


def configure_chat(env, replies):
    client = FakeChatClient(replies)
    services.configure_services(
        approval_pipeline=services._approval_pipeline,
        elicitation=ChatElicitation(client),
        clock=env.clock,
    )
    return client


def reply(**data):
    return json.dumps(data)


def test_send_message_uses_the_real_elicitation_role(env):
    user_id = make_user()
    session = make_session(user_id)
    # Elicitation v0.5 refuses the closing line while a listed option has no
    # earlier question, so the round asks about "Accept" and "Decline" first.
    client = configure_chat(
        env,
        [
            reply(action="ask", question="What is making this hard right now?"),
            reply(action="ask", question="What draws you to accepting the role?"),
            reply(action="ask", question="What would declining cost you?"),
            reply(action="ready", reply=CLOSING),
        ],
    )
    request = SendMessageRequest(message="I want more time with my family.")

    first = services.send_message(user_id, session.session_id, request)
    services.send_message(user_id, session.session_id, request)
    services.send_message(user_id, session.session_id, request)
    fourth = services.send_message(user_id, session.session_id, request)

    assert first.assistant_message.text == "What is making this hard right now?"
    assert first.ready_to_consolidate is False
    assert fourth.assistant_message.text == CLOSING
    assert fourth.ready_to_consolidate is True
    sent = json.loads(client.calls[1]["messages"][1]["content"])
    assert [turn["role"] for turn in sent["chat"]] == ["user", "assistant", "user"]
    assert sent["context_paragraph"] == OPEN.context_paragraph


def test_invalid_model_reply_is_a_retryable_error_and_saves_nothing(env):
    user_id = make_user()
    session = make_session(user_id)
    configure_chat(env, ["not json", "still not json"])
    with pytest.raises(services.RoleUnavailableError):
        services.send_message(
            user_id, session.session_id, SendMessageRequest(message="Hello")
        )
    assert services.get_session(user_id, session.session_id).saved_chat == []


def test_approve_consolidates_the_chat_into_the_decision_text(env):
    user_id = make_user()
    session = make_session(user_id)
    answer = "I want more time with my family."
    configure_chat(
        env,
        [
            reply(action="ask", question="What is making this hard right now?"),
            reply(quotes=[OPEN.context_paragraph, answer], options=["Accept"]),
        ],
    )
    services.send_message(user_id, session.session_id, SendMessageRequest(message=answer))

    services.approve(user_id, session.session_id, ApproveRequest())

    stored = env.store.get_session(user_id, session.decision_id)
    assert stored.decision_text == f"{OPEN.context_paragraph} {answer}"
    assert stored.status == SessionStatus.APPROVED
    assert answer in json.dumps(env.client.captured_requests[0])


def test_approve_without_chat_keeps_the_context_as_decision_text(env):
    user_id = make_user()
    session = make_session(user_id)
    client = configure_chat(env, ["unused"])
    services.approve(user_id, session.session_id, ApproveRequest())
    assert client.call_count == 0
    stored = env.store.get_session(user_id, session.decision_id)
    assert stored.decision_text == OPEN.context_paragraph


def test_approve_consolidation_failure_is_retryable_and_changes_nothing(env):
    user_id = make_user()
    session = make_session(user_id)
    answer = "I want more time with my family."
    configure_chat(
        env,
        [
            reply(action="ask", question="What is making this hard right now?"),
            reply(quotes=["words the person never wrote"], options=["Accept"]),
            reply(quotes=["words the person never wrote"], options=["Accept"]),
            reply(quotes=[answer], options=["Accept"]),
        ],
    )
    services.send_message(user_id, session.session_id, SendMessageRequest(message=answer))

    with pytest.raises(services.RoleUnavailableError):
        services.approve(user_id, session.session_id, ApproveRequest())

    stored = env.store.get_session(user_id, session.decision_id)
    assert stored.status == SessionStatus.PENDING
    assert stored.decision_text == OPEN.context_paragraph
    assert env.client.captured_requests == []

    services.approve(user_id, session.session_id, ApproveRequest())  # retry works
    assert env.store.get_session(user_id, session.decision_id).decision_text == answer


# ------------------------------------------------------ atomic writes


def test_submit_quiz_is_all_or_nothing(env, monkeypatch):
    user_id = make_user()
    questions = load_quiz()[:3]
    answers = {q["question_id"]: q["options"][0]["option_id"] for q in questions}
    real = env.store.append_observation
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk error")
        return real(*args, **kwargs)

    monkeypatch.setattr(env.store, "append_observation", flaky)
    with pytest.raises(RuntimeError):
        services.submit_quiz(user_id, QuizSubmissionRequest(answers=answers))

    assert env.store.list_quiz_responses(user_id) == []
    assert env.store.list_user_observations(user_id) == []
    monkeypatch.setattr(env.store, "append_observation", real)
    assert len(
        services.submit_quiz(user_id, QuizSubmissionRequest(answers=answers)).observations
    ) == 3


def test_send_message_is_all_or_nothing(env, monkeypatch):
    user_id = make_user()
    session = make_session(user_id)
    real = env.store.append_chat_message
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk error")
        return real(*args, **kwargs)

    monkeypatch.setattr(env.store, "append_chat_message", flaky)
    with pytest.raises(RuntimeError):
        services.send_message(
            user_id, session.session_id, SendMessageRequest(message="Hello")
        )
    assert services.get_session(user_id, session.session_id).saved_chat == []


def test_store_transaction_rolls_back_and_nests(env):
    user_id = make_user()
    session = make_session(user_id)
    with pytest.raises(RuntimeError):
        with env.store.transaction():
            env.store.update_session_decision_text(
                user_id, session.decision_id, "first"
            )
            with env.store.transaction():
                env.store.update_session_decision_text(
                    user_id, session.decision_id, "second"
                )
            raise RuntimeError("abort")
    assert (
        env.store.get_session(user_id, session.decision_id).decision_text
        == OPEN.context_paragraph
    )
    with env.store.transaction():
        env.store.update_session_decision_text(user_id, session.decision_id, "kept")
    assert env.store.get_session(user_id, session.decision_id).decision_text == "kept"


def test_update_session_decision_text_is_scoped_and_pending_only(env):
    owner, other = make_user(), make_user("b@example.com")
    session = make_session(owner)
    with pytest.raises(ValueError):
        env.store.update_session_decision_text(other, session.decision_id, "x")
    with pytest.raises(ValueError):
        env.store.update_session_decision_text(owner, session.decision_id, "  ")
    services.approve(owner, session.session_id, ApproveRequest())
    with pytest.raises(ValueError):
        env.store.update_session_decision_text(owner, session.decision_id, "late")


# ---------------------------------------------- real retrieval (C3) adapter


def test_get_advice_uses_the_real_find_relevant_for_this_user_only(env):
    seen = {}

    class Spy:
        def advise(self, session, profile, relevant):
            seen["relevant"] = relevant
            return services.StubAdvisor().advise(session, profile, relevant)

    owner, other = make_user(), make_user("b@example.com")
    mine = make_session(owner)
    services.approve(owner, mine.session_id, ApproveRequest())
    theirs = make_session(other)
    services.approve(other, theirs.session_id, ApproveRequest())
    pending = make_session(owner)
    services.configure_services(
        approval_pipeline=services._approval_pipeline,
        advisor=Spy(),
        find_relevant=RetrievalFinder(
            env.store, FakeEmbedder(dim=8), min_similarity=-1.0
        ),
        clock=env.clock,
    )

    services.get_advice(owner, pending.session_id)

    found = {item.decision_id for item in seen["relevant"]}
    assert found == {mine.decision_id}
    assert theirs.decision_id not in found
    assert seen["relevant"][0].similarity <= 1.0

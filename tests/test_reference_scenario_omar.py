"""F1: the Omar scenario through the services layer, with fake clients only.

Display, retrieval, chat, advice, approval, extraction, profile update and the
T06 transition, on the labeled synthetic history SYN_OMAR (Task 5). The real
model run is scripts/run_omar_real.py; no test makes a real API call.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from decision_mirror.app import auth, services
from decision_mirror.app.roles import (
    ChatAdvisor,
    ChatElicitation,
    ChatRanker,
    RetrievalFinder,
)
from decision_mirror.app.schemas import (
    ApproveRequest,
    OpenSessionRequest,
    QuizSubmissionRequest,
    SendMessageRequest,
)
from decision_mirror.common.config import Settings
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.profiling.self_consistency import compute_t06
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.sessions.approval import ApprovalPipeline
from decision_mirror.retrieval.retrieval import find_relevant

from tests.omar_support import (
    CHECKPOINT_4,
    CHECKPOINT_9,
    LIVE_CONTEXT,
    LIVE_MESSAGES,
    LIVE_OPTIONS,
    LODGE_CONTEXT,
    NOW,
    PASSWORD,
    ScriptedExtraction,
    chat_replies,
    omar,
    persist_decisions,
    quiz_answers,
)

SETTINGS = Settings()


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "omar.db"))
    auth.clear_store_cache()
    store = auth.get_store()
    clock = Clock()
    chat = FakeChatClient(chat_replies())
    extraction = ScriptedExtraction()
    embedder = FakeEmbedder(dim=384)
    pipeline = ApprovalPipeline(
        store=store,
        client=extraction,
        prompt="Test extraction prompt.",
        prompt_version="2.0",
        prompt_sha256="a" * 64,
        model_version="test-model",
        embedder=embedder,
        settings=SETTINGS,
        clock=clock,
    )
    services.configure_store(store)
    services.configure_services(
        approval_pipeline=pipeline,
        elicitation=ChatElicitation(chat),
        advisor=ChatAdvisor(chat, store, settings=SETTINGS),
        ranker=ChatRanker(chat),
        find_relevant=RetrievalFinder(store, embedder, min_similarity=0.0),
        clock=clock,
        settings=SETTINGS,
    )
    yield type(
        "World",
        (),
        {
            "store": store,
            "chat": chat,
            "extraction": extraction,
            "embedder": embedder,
            "clock": clock,
        },
    )
    services.configure_services()
    store.close()
    auth.clear_store_cache()


def t06(world, user_id):
    states = compute_t06(world.store.list_sessions(user_id), SETTINGS)
    return {
        trait.value: (round(state.value, 2), state.usable_count, state.shift_flag)
        for trait, state in states.items()
    }


def test_omar_history_is_the_labeled_synthetic_scenario():
    decisions = omar()["decisions"]
    assert [d["id"] for d in decisions] == [f"SYN_OMAR_{n:02d}" for n in range(1, 10)]
    assert all(d["synthetic"] and d["status"] == "approved" for d in decisions)
    assert [d["date"] for d in decisions] == sorted(d["date"] for d in decisions)


def test_omar_end_to_end_through_the_services(world):
    history = omar()["decisions"]
    user_id = services.register("omar@example.com", PASSWORD, True).user_id

    # 1. Display: a quiz-only user sees initial scores and no confidence.
    services.submit_quiz(user_id, QuizSubmissionRequest(answers=quiz_answers()))
    quiz_only = services.get_profile(user_id)
    assert [t.trait_id for t in quiz_only.traits] == [f"T0{i}" for i in range(1, 7)]
    for trait in quiz_only.traits[:5]:
        assert trait.score is not None and trait.confidence is None

    # 2. Four decisions: confidence appears, T06 matches the 4-decision checkpoint.
    persist_decisions(world.store, user_id, history[:4])
    four = services.get_profile(user_id)
    assert all(t.confidence is not None for t in four.traits[:5])
    checkpoint = t06(world, user_id)
    assert checkpoint == CHECKPOINT_4
    states = compute_t06(world.store.list_sessions(user_id), SETTINGS)
    assert {state.tier for state in states.values()} == {"moderate"}

    # 3. Eight stored decisions, then one live decision.
    persist_decisions(world.store, user_id, history[4:8])
    assert len(services.get_history(user_id, "all").entries) == 8 * 6
    # Retrieval: only this user's own approved Omar decisions, best match first.
    found = find_relevant(
        user_id, LODGE_CONTEXT, 3, store=world.store, embedder=world.embedder,
        min_similarity=0.0,
    )
    assert found[0].decision_id == "SYN_OMAR_02"
    assert len(found) == 3
    assert all(item.decision_id.startswith("SYN_OMAR_") for item in found)
    assert [item.similarity for item in found] == sorted(
        (item.similarity for item in found), reverse=True
    )

    session = services.open_session(
        user_id,
        OpenSessionRequest(
            name="Project outline", context_paragraph=LIVE_CONTEXT, options=LIVE_OPTIONS
        ),
    )
    assert session.status == "pending" and not session.decision_id.startswith("SYN_")

    # 4. Chat with the Elicitation role until it is ready.
    first = services.send_message(
        user_id, session.session_id, SendMessageRequest(message=LIVE_MESSAGES[0])
    )
    assert first.ready_to_consolidate is False
    second = first
    while not second.ready_to_consolidate:
        second = services.send_message(
            user_id, session.session_id, SendMessageRequest(message=LIVE_MESSAGES[1])
        )
    assert second.ready_to_consolidate is True

    # 5. Advice: a reading, then a ranking of every option, citing only
    # evidence that was sent (Stage 4.3/4.4).
    advice = services.get_advice(user_id, session.session_id)
    assert advice.pattern.strip() and advice.tension.strip()
    assert advice.ranking_status == "ranked"
    assert sorted(item.option for item in advice.ranked_options) == sorted(LIVE_OPTIONS)
    assert [item.rank for item in advice.ranked_options] == [1, 2, 3]
    advice_call = next(
        call
        for call in world.chat.calls
        if "similar_decisions" in call["messages"][1]["content"]
    )
    payload = json.loads(advice_call["messages"][1]["content"])
    assert payload["history"]["level"] == "established"
    assert "user_id" not in advice_call["messages"][1]["content"]
    ranker_payload = json.loads(
        next(
            call["messages"][1]["content"]
            for call in world.chat.calls
            if "session_evidence" in call["messages"][1]["content"]
            and "chat" not in call["messages"][1]["content"]
        )
    )
    assert "chat" not in ranker_payload
    # Every citation in the ranking resolves to evidence that was sent.
    from decision_mirror.advisory.ranker import citations_in, resolve_citations

    cited = {
        citation
        for item in advice.ranked_options
        for citation in citations_in(item.justification)
    }
    assert cited and cited == set(resolve_citations(
        [item.model_dump() for item in advice.ranked_options], ranker_payload
    ))
    # The basis names the same evidence by the same ids.
    assert {item.id for item in advice.basis} <= {
        item["id"]
        for key in ("tendencies", "similar_decisions", "session_evidence")
        for item in ranker_payload.get(key) or []
    }

    # 6. Approval: consolidate, extract, save, embed.
    world.clock.now = NOW + timedelta(hours=1)
    approved = services.approve(user_id, session.session_id, ApproveRequest())
    assert approved.status == "approved"
    stored = world.store.get_session(user_id, session.decision_id)
    assert stored.decision_text == " ".join(LIVE_MESSAGES)
    assert world.extraction.captured_requests[0]["decision_text"] == " ".join(LIVE_MESSAGES)
    assert stored.retry_flag is False
    assert len(world.store.get_embeddings(user_id, world.embedder.model_version)) >= 1

    # 7. Profile update and the T06 transition to the 9-decision checkpoint.
    nine = services.get_profile(user_id)
    assert all(t.confidence is not None for t in nine.traits[:5])
    assert t06(world, user_id) == CHECKPOINT_9
    after = compute_t06(world.store.list_sessions(user_id), SETTINGS)
    # Tier transition: 4 usable decisions are "moderate", 8 or more are
    # "strong"; T03 has 8 usable because only the ninth decision has no T03
    # evidence, and SYN_OMAR_05's external_constraint stays context only.
    assert {trait.value: state.tier for trait, state in after.items()} == {
        "T01": "strong", "T02": "strong", "T03": "strong",
        "T04": "strong", "T05": "strong",
    }

    # 8. History: the chart reads decision dates; synthetic ids keep their prefix.
    entries = services.get_history(user_id, "all").entries
    live = [e for e in entries if e.decision_id == session.decision_id]
    assert len(live) == 6 and {e.observed_at for e in live} == {session.decision_date}
    synthetic = [e for e in entries if e.decision_id.startswith("SYN_")]
    assert len(synthetic) == 8 * 6
    assert entries == sorted(entries, key=lambda e: e.observed_at)


def test_omar_history_never_reaches_another_user(world):
    owner = services.register("omar@example.com", PASSWORD, True).user_id
    other = services.register("other@example.com", PASSWORD, True).user_id
    persist_decisions(world.store, owner, omar()["decisions"][:8])

    leaked = find_relevant(
        other, LODGE_CONTEXT, 5, store=world.store, embedder=world.embedder,
        min_similarity=0.0,
    )
    assert leaked == []
    assert services.get_history(other, "all").entries == []
    assert services.list_sessions(other).sessions == []
    assert all(
        trait.confidence is None for trait in services.get_profile(other).traits[:5]
    )


def test_a_failed_extraction_keeps_omar_approved_and_flagged_with_history_intact(world):
    user_id = services.register("omar@example.com", PASSWORD, True).user_id
    persist_decisions(world.store, user_id, omar()["decisions"][:8])
    before = t06(world, user_id)
    session = services.open_session(
        user_id,
        OpenSessionRequest(context_paragraph=LIVE_CONTEXT, options=LIVE_OPTIONS),
    )
    services.configure_services(
        approval_pipeline=ApprovalPipeline(
            store=world.store,
            client=type(
                "Bad",
                (),
                {
                    "captured_requests": [],
                    "complete": lambda self, prompt, request: __import__(
                        "decision_mirror.extraction.llm_client", fromlist=["Completion"]
                    ).Completion("not json", "stop", {"total_tokens": 0}),
                },
            )(),
            prompt="p",
            prompt_version="2.0",
            prompt_sha256="a" * 64,
            model_version="test-model",
            embedder=world.embedder,
            settings=SETTINGS,
            clock=world.clock,
        ),
        clock=world.clock,
    )

    services.approve(user_id, session.session_id, ApproveRequest())

    stored = world.store.get_session(user_id, session.decision_id)
    assert stored.status == "approved" and stored.retry_flag is True
    assert t06(world, user_id) == before

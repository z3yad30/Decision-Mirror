"""The profile paragraph is written once per approval, never on page load."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from decision_mirror.advisory.describer import EMPTY_PROFILE_TEXT
from decision_mirror.app import auth, services
from decision_mirror.app.schemas import ApproveRequest, OpenSessionRequest
from decision_mirror.common.config import Settings
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder
from decision_mirror.sessions.approval import ApprovalPipeline

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
PASSWORD = "Reflect2026!"
WRITTEN = (
    "You weigh the upside against the downside before you commit, and you keep "
    "the people close to you in the picture."
)
SECOND = "You decide quickly once the options are clear."

OPEN = OpenSessionRequest(
    name="Job offer",
    context_paragraph="I was offered a new role with a smaller team.",
    options=["Accept", "Decline"],
)


class Describer:
    """A describer that writes on demand, or fails on demand."""

    prompt_version = "v0.2"

    def __init__(self, text: str = WRITTEN, fails: bool = False) -> None:
        self.text = text
        self.fails = fails
        self.calls = 0

    def describe_person(self, traits, evidence=()):
        self.calls += 1
        if self.fails:
            raise RuntimeError("model down")
        return self.text


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "profile.db"))
    auth.clear_store_cache()
    store = auth.get_store()
    clock = lambda: NOW  # noqa: E731 - a fixed clock keeps the rows predictable
    pipeline = ApprovalPipeline(
        store=store,
        client=MockClient(),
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
    yield type("Env", (), {"store": store, "pipeline": pipeline, "clock": clock})
    services.configure_services()
    auth.clear_store_cache()


def wire(env, describer):
    services.configure_services(
        approval_pipeline=env.pipeline,
        describer=describer,
        clock=env.clock,
    )


def make_user(email="a@example.com"):
    return services.register(email, PASSWORD, True).user_id


def approve_one(env, user_id, describer, text=None):
    wire(env, describer)
    session = services.open_session(user_id, OPEN)
    if text is not None:
        services.configure_store(env.store)
        env.store.update_session_text(user_id, session.decision_id, text)
    services.approve(user_id, session.session_id, ApproveRequest())
    return session


def test_approval_writes_the_paragraph_once_and_loading_reads_it(
    env, monkeypatch
):
    user_id = make_user()
    describer = Describer()
    approve_one(env, user_id, describer)

    assert describer.calls == 1
    row = env.store.get_profile_description(user_id)
    assert row is not None and row["description"] == WRITTEN

    # Reading the profile must not reach the model at all.
    monkeypatch.setattr(
        describer,
        "describe_person",
        lambda *a, **k: pytest.fail("the model was called on load"),
    )
    for _ in range(3):
        assert services.get_profile(user_id).description == WRITTEN


def test_a_failed_generation_stores_nothing_and_the_page_says_so(env):
    user_id = make_user()
    describer = Describer(fails=True)
    approve_one(env, user_id, describer)

    assert describer.calls == 1
    assert env.store.get_profile_description(user_id) is None
    assert (
        services.get_profile(user_id).description
        == services._PROFILE_DESCRIPTION_UNAVAILABLE
    )


def test_every_approval_replaces_the_stored_paragraph(env):
    user_id = make_user()
    approve_one(env, user_id, Describer())
    assert services.get_profile(user_id).description == WRITTEN

    approve_one(env, user_id, Describer(SECOND))

    assert services.get_profile(user_id).description == SECOND


def test_a_failed_second_generation_never_serves_the_older_paragraph(env):
    user_id = make_user()
    approve_one(env, user_id, Describer())

    approve_one(env, user_id, Describer(fails=True))

    description = services.get_profile(user_id).description
    assert description == services._PROFILE_DESCRIPTION_UNAVAILABLE
    assert description != WRITTEN


def test_without_a_describer_the_page_says_the_summary_is_unavailable(env):
    user_id = make_user()
    approve_one(env, user_id, None)

    assert env.store.get_profile_description(user_id) is None
    assert (
        services.get_profile(user_id).description
        == services._PROFILE_DESCRIPTION_UNAVAILABLE
    )


def test_a_profile_with_no_scores_keeps_the_empty_profile_sentence(env):
    user_id = make_user()

    assert services.get_profile(user_id).description == EMPTY_PROFILE_TEXT


class Clock:
    """A monotonic clock a test can move without sleeping."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_an_existing_account_gets_a_paragraph_on_its_first_load(env):
    # An account whose decisions were approved before paragraphs were stored.
    user_id = make_user()
    approve_one(env, user_id, None)
    assert env.store.get_profile_description(user_id) is None

    describer = Describer()
    wire(env, describer)

    assert services.get_profile(user_id).description == WRITTEN
    assert describer.calls == 1
    assert env.store.get_profile_description(user_id)["description"] == WRITTEN

    # And it is served from the store from then on.
    assert services.get_profile(user_id).description == WRITTEN
    assert describer.calls == 1


def test_a_failed_backfill_is_not_retried_on_every_load(env, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(services, "_monotonic", clock)
    user_id = make_user()
    approve_one(env, user_id, None)

    describer = Describer(fails=True)
    wire(env, describer)

    for _ in range(3):
        assert (
            services.get_profile(user_id).description
            == services._PROFILE_DESCRIPTION_UNAVAILABLE
        )
    assert describer.calls == 1

    # Once the window passes, the next load tries again.
    clock.now += services._PROFILE_BACKFILL_WINDOW_SECONDS + 1
    assert (
        services.get_profile(user_id).description
        == services._PROFILE_DESCRIPTION_UNAVAILABLE
    )
    assert describer.calls == 2


def test_a_new_approval_clears_the_backfill_window(env, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(services, "_monotonic", clock)
    user_id = make_user()
    approve_one(env, user_id, None)
    wire(env, Describer(fails=True))
    services.get_profile(user_id)  # fails, starts the window

    # The next approval must generate straight away, without waiting it out.
    approve_one(env, user_id, Describer(SECOND))

    assert services.get_profile(user_id).description == SECOND

"""Which provider and model produced a result is stored with the result.

Stage 4.4's traceability already records the prompt; the gateway records the
provider that actually answered, so a reading can be traced to Cloudflare or
Groq and to the model id that replied.
"""
from __future__ import annotations

import pytest

from decision_mirror.common import gateway as gateway_module
from decision_mirror.common.gateway import Gateway, ProviderReply
from decision_mirror.storage.sqlite_store import SQLiteStore


@pytest.fixture()
def store():
    instance = SQLiteStore(":memory:")
    instance.create_user("U001", "2026-12-01T10:00:00Z")
    instance.create_session(
        user_id="U001",
        decision_id="D001",
        session_id="S001",
        decision_text="Should I accept the internship?",
        decision_date="2026-11-20T10:00:00+00:00",
        approval_date="2026-11-21T10:00:00+00:00",
        status="approved",
        advisor_top_choice=True,
        retry_flag=False,
        synthetic=False,
        name="Internship",
        context_paragraph=None,
        options=["Accept", "Decline"],
    )
    yield instance
    instance.close()


def test_a_chat_message_keeps_the_provider_and_model(store):
    store.append_chat_message(
        "U001", "S001", "msg-000000-aaaaaa", "system", "A reading.",
        "2026-12-01T10:00:00Z",
        prompt_version="advisor-v1.1",
        prompt_sha256="a" * 64,
        model_version="@cf/openai/gpt-oss-120b",
        provider="cloudflare",
    )

    row = store.list_chat_messages("U001", "S001")[0]

    assert row["provider"] == "cloudflare"
    assert row["model_version"] == "@cf/openai/gpt-oss-120b"


def test_a_reading_keeps_who_advised_and_who_ranked(store):
    store.append_chat_message(
        "U001", "S001", "msg-000000-aaaaaa", "system", "A reading.",
        "2026-12-01T10:00:00Z",
    )
    store.save_advice_reading(
        "U001", "reading-1", "S001", "msg-000000-aaaaaa", "pattern", "tension",
        "[]", "failed", "[]", "{}", None, None, None, None, "gpt-oss-120b",
        "2026-12-01T10:00:01Z",
        provider="cloudflare", ranker_provider="groq",
    )

    row = store.get_advice_reading_for_message("U001", "msg-000000-aaaaaa")

    assert row["provider"] == "cloudflare"
    assert row["ranker_provider"] == "groq"


def test_a_retried_ranking_records_the_provider_that_answered_it(store):
    store.append_chat_message(
        "U001", "S001", "msg-000000-aaaaaa", "system", "A reading.",
        "2026-12-01T10:00:00Z",
    )
    store.save_advice_reading(
        "U001", "reading-1", "S001", "msg-000000-aaaaaa", "pattern", "tension",
        "[]", "failed", "[]", "{}", None, None, None, None, "gpt-oss-120b",
        "2026-12-01T10:00:01Z",
        provider="cloudflare",
    )

    store.update_advice_ranking(
        "U001", "reading-1", "[]", "ranked", None, None, ranker_provider="groq"
    )

    row = store.get_advice_reading_for_message("U001", "msg-000000-aaaaaa")
    assert row["ranker_provider"] == "groq"


def test_an_extraction_result_keeps_the_provider(store):
    from tests.test_storage_contract import make_extraction_result

    store.save_extraction_result(
        "U001", "D001", make_extraction_result(), provider="cloudflare"
    )

    row = store.connection.execute(
        "SELECT provider FROM extraction_results WHERE decision_id = 'D001'"
    ).fetchone()

    assert row["provider"] == "cloudflare"


def test_the_gateway_remembers_which_provider_answered():
    reply = ProviderReply(
        text="ok", provider="groq", model="openai/gpt-oss-120b", latency_ms=5
    )
    gateway_module._remember(reply)

    assert gateway_module.last_provider() == "groq"
    assert gateway_module.last_model() == "openai/gpt-oss-120b"


def test_no_answer_yet_means_no_provider(monkeypatch):
    monkeypatch.setattr(gateway_module, "_recent", type("L", (), {})())

    assert gateway_module.last_reply() is None
    assert gateway_module.last_provider() is None
    assert gateway_module.last_model() is None

"""Stage 3, review D4: the English-only guard."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from decision_mirror.app import api, auth
from decision_mirror.app.runtime import Runtime
from decision_mirror.common.language import ENGLISH_ONLY_MESSAGE, looks_english, require_english
from decision_mirror.common.llm import FakeChatClient
from decision_mirror.extraction.llm_client import MockClient
from decision_mirror.retrieval.embedder import FakeEmbedder

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"
ARABIC_CONTEXT = "\u0623\u0631\u064a\u062f \u0623\u0646 \u0623\u062a\u0631\u0643 \u0639\u0645\u0644\u064a"
ONE_ARABIC_WORD = "I want to leave my job \u0642\u0631\u064a\u0628\u0627"


def test_english_text_passes():
    assert looks_english("I want to leave my job but I am scared of the money.")
    assert looks_english("Caf\u00e9 or another place, I cannot decide.")


def test_arabic_text_is_refused():
    assert not looks_english(ARABIC_CONTEXT)


def test_mixed_text_is_refused_when_arabic_dominates():
    assert not looks_english("\u0623\u0631\u064a\u062f \u0623\u0646 \u0623\u062a\u0631\u0643 my job \u0639\u0645\u0644\u064a \u0627\u0644\u0622\u0646")


def test_english_with_one_arabic_word_is_refused_on_purpose():
    """The rule is simple and the message tells the person what to do."""
    assert not looks_english(ONE_ARABIC_WORD)


@pytest.mark.parametrize("text", ["", "   ", "12345", "?!...", "\U0001f642\U0001f642"])
def test_a_text_with_no_letters_is_not_judged(text):
    assert looks_english(text)


def test_a_url_does_not_decide_the_language():
    assert looks_english("Read this: https://example.com/\u0645\u0642\u0627\u0644 and tell me")


def test_require_english_raises_the_products_own_wording():
    with pytest.raises(ValueError) as error:
        require_english(ARABIC_CONTEXT)
    assert str(error.value) == ENGLISH_ONLY_MESSAGE


# ---------------------------------------------------------------- through the API
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DM_DATABASE_PATH", str(tmp_path / "api.db"))
    auth.clear_store_cache()
    api.set_runtime(
        Runtime(
            extraction_client=MockClient(),
            chat_client=FakeChatClient(["Which part worries you most?"]),
            embedder=FakeEmbedder(dim=8),
            prompt="Test extraction prompt.",
            prompt_version="2.0",
            prompt_sha256="a" * 64,
            model_version="test-model",
            clock=lambda: NOW,
        )
    )
    yield TestClient(api.app)
    api.set_runtime(None)
    auth.get_store().close()
    auth.clear_store_cache()


def _user(client):
    body = client.post(
        "/auth/register",
        json={"email": "a@example.com", "password": PASSWORD, "accepted_privacy_notice": True},
    ).json()
    return {"Authorization": f"Bearer {body['access_token']}"}


def test_opening_a_session_in_arabic_is_a_400_with_the_message(client):
    headers = _user(client)
    response = client.post(
        "/sessions",
        json={
            "name": "Job",
            "context_paragraph": ARABIC_CONTEXT,
            "options": ["Accept", "Decline"],
        },
        headers=headers,
    )
    assert response.status_code == 400
    assert response.json()["detail"] == ENGLISH_ONLY_MESSAGE


def test_an_option_in_arabic_is_refused_too(client):
    headers = _user(client)
    response = client.post(
        "/sessions",
        json={
            "name": "Job",
            "context_paragraph": "I was offered a role.",
            "options": ["Accept", ARABIC_CONTEXT],
        },
        headers=headers,
    )
    assert response.status_code == 400
    assert response.json()["detail"] == ENGLISH_ONLY_MESSAGE


def test_a_message_in_arabic_is_refused(client):
    headers = _user(client)
    opened = client.post(
        "/sessions",
        json={
            "name": "Job",
            "context_paragraph": "I was offered a role with a smaller team.",
            "options": ["Accept", "Decline"],
        },
        headers=headers,
    ).json()
    response = client.post(
        f"/sessions/{opened['session_id']}/messages",
        json={"message": ARABIC_CONTEXT},
        headers=headers,
    )
    assert response.status_code == 400
    assert response.json()["detail"] == ENGLISH_ONLY_MESSAGE


# ---------------------------------------------------------------- Arabizi
ARABIZI = [
    "ana mesh 3aref a2ool eh, el shoghl gedeed",
    "m3ayya a2ool el kalam da",
    "el mawdo3 da sa3b 3alaya awy",
    "5alas, 7atetkalem ma3 el manager bokra",
    "mesh 3aref law da 8alat wala la2",
    "ya3ni eh el ma3na beta3 el offer da",
    "howa 3ayez yerga3 tany lel team",
    "a7san 7aga howa eny astana shwaya",
    "ana ba7eb el shoghl da bas 5ayef men el commitment",
]

NORMAL_ENGLISH = [
    "I have 3 days remote and a 2nd round interview on the 5th.",
    "The salary is 120k and the bonus is 5 percent.",
    "The 5G plan costs 30 dollars a month.",
    "We ran an A/B test and the 2nd variant won.",
    "Meet me at 9am or 5pm, whichever suits the 3 of us.",
    "The 3d model took 2 hours to render.",
    "She has 2 offers: one at 85k, one at 90k.",
    "I need to decide by 2026-12-20.",
    "The office is 5km away and the train takes 20 minutes.",
    "Version 2.5.1 fixed the bug in the 8th release.",
    "My rent is 40% of my income right now.",
    "Call me on the 2nd, after 7pm.",
    "I read 3 articles about the 2026 market.",
    "There are 4 people on the team and 2 of them are remote.",
    "The 7th option is cheaper by 15 dollars.",
    "It is a 5-year plan with a 2-year break clause.",
    "The B2B pilot starts on the 3rd of March at 8:30.",
]


@pytest.mark.parametrize("text", ARABIZI)
def test_arabizi_is_not_english(text):
    assert not looks_english(text)


@pytest.mark.parametrize("text", NORMAL_ENGLISH)
def test_english_with_numbers_and_units_is_still_english(text):
    assert looks_english(text)


def test_one_arabizi_word_alone_does_not_decide_it():
    """The rule is two or more, so one word is left to the other checks."""
    assert looks_english("The word a7san came up in a quote I read.")


def test_a_hex_id_is_not_arabizi():
    assert looks_english("The build is 3f7a29 and the log is 8b2c55.")

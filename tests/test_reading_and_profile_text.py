"""The reading is written once per turn, and the profile text speaks in words."""

from __future__ import annotations

import json

import pytest

from decision_mirror.advisory import describer
from decision_mirror.app import services
from decision_mirror.app.roles import ChatElicitation
from decision_mirror.common.llm import FakeChatClient

from test_services import (  # noqa: F401  (the fixtures and helpers of that module)
    OPEN,
    configure_chat,
    env,
    make_session,
    make_user,
    reply,
)

ADVICE = json.dumps(
    {
        "pattern": "You keep going back and forth. Family comes first for you.",
        "tension": "Your words pull toward Berlin while your history pulls home.",
    }
)


def test_a_second_advice_request_returns_the_stored_reading(env):
    user_id = make_user()
    session = make_session(user_id)
    configure_chat(
        env,
        [reply(action="ask", question="What matters most here?"), ADVICE],
    )
    services.send_message(
        user_id, session.session_id, services.SendMessageRequest(message="My family.")
    )

    first = services.get_advice(user_id, session.session_id)
    second = services.get_advice(user_id, session.session_id)

    assert second.pattern == first.pattern
    assert second.tension == first.tension
    readings = [
        message
        for message in services.get_session(user_id, session.session_id).saved_chat
        if message.text.startswith(services.ADVICE_OPENING)
    ]
    assert len(readings) == 1


def test_a_new_message_after_a_reading_gets_a_new_one(env):
    user_id = make_user()
    session = make_session(user_id)
    configure_chat(
        env,
        [
            reply(action="ask", question="What matters most here?"),
            ADVICE,
            reply(
                action="ready",
                reply="You are right, let me write it again with that.",
            ),
            json.dumps(
                {
                    "pattern": "You corrected me: the offer expires in two weeks.",
                    "tension": "The clock now sits inside the family question.",
                }
            ),
        ],
    )
    services.send_message(
        user_id, session.session_id, services.SendMessageRequest(message="My family.")
    )
    first = services.get_advice(user_id, session.session_id)
    services.send_message(
        user_id,
        session.session_id,
        services.SendMessageRequest(message="Actually the offer expires in two weeks."),
    )
    second = services.get_advice(user_id, session.session_id)

    assert second is not None and first is not None
    readings = [
        message
        for message in services.get_session(user_id, session.session_id).saved_chat
        if message.text.startswith(services.ADVICE_OPENING)
    ]
    assert len(readings) == 2


def test_the_person_summary_has_no_numbers_or_trait_names():
    client = FakeChatClient(
        [
            json.dumps(
                {
                    "description": (
                        "You weigh what is steady against what could grow. "
                        "Family comes before your own plans."
                    )
                }
            )
        ]
    )
    from decision_mirror.common.models import TraitId

    traits = [
        describer.TraitInput(TraitId.T01, 0.62, 0.5, False),
        describer.TraitInput(TraitId.T02, 0.51, 0.5, False),
    ]
    result = describer.describe_person(
        client, traits, ["I would rather keep the steady income."]
    )

    assert result.text.startswith("You weigh what is steady")
    sent = json.loads(client.calls[0]["messages"][1]["content"])
    assert set(sent) == {"tendencies", "evidence"}
    # The strength is context for the model; the description itself has no number.
    assert not any(char.isdigit() for char in result.text)


@pytest.mark.parametrize(
    "text",
    [
        "T01 Risk Tolerance sits at 0.62, towards the risk-seeking end. T02 Time Horizon sits at 0.51.",
        "You lean towards the risk-seeking end. You plan far ahead.",
        "Your profile shows two patterns. You wait for certainty.",
        "You weigh what is steady. You keep your options open. You move slowly. You ask for advice. You wait.",
    ],
)
def test_the_person_summary_rejects_numbers_ids_and_trait_talk(text):
    with pytest.raises(describer.DescriberOutputError):
        describer.validate_person_description(text)

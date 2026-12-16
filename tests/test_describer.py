"""Tests for the Describer role (C6). No network: the model is a FakeChatClient."""
import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from decision_mirror.advisory import describer
from decision_mirror.advisory.describer import (
    EMPTY_PROFILE_TEXT,
    LOW_CONFIDENCE_BELOW,
    MAX_DESCRIPTION_CHARS,
    DescriberError,
    DescriberOutputError,
    describe,
    prepare_traits,
    validate_description,
)
from decision_mirror.advisory.prompt_registry import load_prompt
from decision_mirror.common.llm import FakeChatClient

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "describer_profiles.json").read_text("utf-8")
)["cases"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("the Describer tests must not use the network")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def reply(text):
    return json.dumps({"description": text})


def profile(name):
    return FIXTURES[name]["profile"]


def run(name, text=None, **kwargs):
    client = FakeChatClient([reply(text if text is not None else FIXTURES[name]["reply"])])
    return client, describe(client, profile(name), **kwargs)


def rejected(name, text, *fragments):
    traits = prepare_traits(profile(name))
    with pytest.raises(DescriberOutputError) as info:
        validate_description(text, traits)
    message = " | ".join(info.value.errors).lower()
    for fragment in fragments:
        assert fragment.lower() in message, message


# --- A: basic ------------------------------------------------------------------


def test_a_basic_description_is_returned_with_the_prompt_version():
    client, result = run("sufficient")
    loaded = load_prompt("describer", "v0.1")
    assert result.text == FIXTURES["sufficient"]["reply"]
    assert result.used_model
    assert result.prompt_version == loaded.version
    assert result.prompt_sha256 == loaded.sha256
    assert client.call_count == 1


def test_the_registered_prompt_is_the_real_draft_prompt():
    loaded = load_prompt("describer")
    assert not loaded.placeholder
    assert loaded.status == "draft"
    assert loaded.matches_registry
    assert "Status: draft" in loaded.text


# --- B: preservation -----------------------------------------------------------


def test_b_the_model_receives_only_names_scores_and_confidences():
    client, _ = run("sufficient")
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert set(payload) == {"traits"}
    assert [t["trait_id"] for t in payload["traits"]] == ["T01", "T02", "T03", "T04", "T05"]
    for sent in payload["traits"]:
        assert set(sent) == {
            "trait_id", "trait_name", "score", "confidence", "confidence_level",
        }
    first = payload["traits"][0]
    assert (first["score"], first["confidence"]) == (0.22, 0.81)


def test_b_numbers_are_repeated_accurately_and_nothing_is_added():
    _, result = run("sufficient")
    for number in ("0.22", "0.74", "0.5", "0.35", "0.61"):
        assert number in result.text


def test_b_values_are_rounded_to_two_decimals_before_sending():
    client = FakeChatClient([reply("Risk tolerance leans risk-averse (0.33). Nothing else is described.")])
    describe(client, {"T01": {"score": 0.3333333, "confidence": 0.9123}})
    sent = json.loads(client.calls[0]["messages"][1]["content"])["traits"][0]
    assert (sent["score"], sent["confidence"]) == (0.33, 0.91)


def test_b_trait_state_objects_and_trait_ids_are_accepted():
    from decision_mirror.common.models import TraitId

    state = SimpleNamespace(score=0.3, confidence=0.9, n_decision=7)
    client = FakeChatClient([reply("Risk tolerance leans risk-averse (0.3). Nothing else is described.")])
    result = describe(client, {TraitId.T01: state, TraitId.T06: SimpleNamespace(score=0.9, confidence=1)})
    assert result.used_model
    assert "T06" not in client.calls[0]["messages"][1]["content"]
    assert "n_decision" not in client.calls[0]["messages"][1]["content"]


def test_percentages_of_supplied_values_are_allowed():
    traits = prepare_traits(profile("sufficient"))
    assert validate_description("Risk tolerance is at 22% towards risk-seeking. Nothing else is described.", traits)


# --- C: invented numbers -------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Risk tolerance leans risk-averse (0.25).",
        "Risk tolerance leans risk-averse, about 3 points from the middle.",
        "Risk tolerance leans risk-averse at 40%.",
        "Risk tolerance leans risk-averse, based on 12 entries.",
        "Risk tolerance leans risk-averse in two of three cases.",
    ],
)
def test_c_a_number_that_was_not_supplied_is_rejected(text):
    rejected("sufficient", text, "number")


def test_c_an_invented_number_in_a_reply_goes_through_retry_and_fails():
    bad = reply("Risk tolerance leans risk-averse (0.99).")
    client = FakeChatClient([bad, bad])
    with pytest.raises(DescriberOutputError):
        describe(client, profile("sufficient"))
    assert client.call_count == 2


# --- D: invented traits --------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Self-Consistency is high.",
        "Risk tolerance leans risk-averse (0.22). T06 is stable.",
        "Decisiveness speed is quick.",
    ],
)
def test_d_a_trait_that_was_not_supplied_is_rejected(text):
    traits = prepare_traits({"T01": profile("sufficient")["T01"]})
    with pytest.raises(DescriberOutputError) as info:
        validate_description(text, traits)
    assert "not supplied" in str(info.value)


def test_d_a_trait_with_an_unrelated_name_is_rejected_by_wording():
    traits = prepare_traits({"T01": {"score": 0.4, "confidence": 0.9}})
    with pytest.raises(DescriberOutputError):
        validate_description("The person seems analytical and future-focused.", traits)


def test_leaving_a_supplied_trait_out_is_allowed():
    traits = prepare_traits(profile("sufficient"))
    assert validate_description("Risk tolerance leans risk-averse (0.22). Other traits are left out.", traits)


# --- E: judgment language ------------------------------------------------------


@pytest.mark.parametrize(
    "word", ["good", "bad", "irrational", "inconsistent", "better", "weak", "should", "reckless"]
)
def test_e_judgment_language_is_rejected(word):
    rejected("sufficient", f"Risk tolerance is {word} here (0.22).", "judgment")


def test_e_a_word_that_only_contains_a_judgment_word_is_fine():
    traits = prepare_traits(profile("sufficient"))
    assert validate_description("Risk tolerance leans risk-averse (0.22), goodness aside. Other traits are left out.", traits)


# --- F: length -----------------------------------------------------------------


def test_f_long_text_is_rejected():
    text = "Risk tolerance leans risk-averse (0.22). " + "It is plain. " * 50
    assert len(text) > MAX_DESCRIPTION_CHARS
    rejected("sufficient", text, "longer than")


def test_f_text_at_the_limit_is_accepted():
    traits = prepare_traits(profile("sufficient"))
    head = "Risk tolerance leans risk-averse (0.22). Nothing else is described."
    text = head + " x" * ((MAX_DESCRIPTION_CHARS - len(head)) // 2)
    assert len(text) <= MAX_DESCRIPTION_CHARS
    assert validate_description(text, traits)


@pytest.mark.parametrize("text", ["", "   ", None, 5])
def test_empty_or_non_string_is_rejected(text):
    with pytest.raises(DescriberOutputError):
        validate_description(text, prepare_traits(profile("sufficient")))


def test_markdown_is_rejected():
    rejected("sufficient", "- Risk tolerance leans risk-averse (0.22).", "markdown")


# --- G: low confidence ---------------------------------------------------------


def test_g_the_low_confidence_line_follows_the_aggregation_policy():
    assert LOW_CONFIDENCE_BELOW == 0.5  # one unit of weighted evidence, W/(W+1)
    quiz_only_max, three_moderate_decisions = 0.43, 0.68
    traits = prepare_traits(
        {
            "T01": {"score": 0.3, "confidence": quiz_only_max},
            "T02": {"score": 0.3, "confidence": three_moderate_decisions},
        }
    )
    assert [t.low_confidence for t in traits] == [True, False]


def test_g_low_confidence_traits_are_sent_as_low():
    client, _ = run("low_confidence")
    levels = {
        t["trait_id"]: t["confidence_level"]
        for t in json.loads(client.calls[0]["messages"][1]["content"])["traits"]
    }
    assert levels == {"T01": "low", "T02": "adequate", "T03": "low"}


def test_g_a_tentative_reply_is_accepted():
    _, result = run("low_confidence")
    assert "tentatively" in result.text


@pytest.mark.parametrize(
    "text",
    [
        "Risk tolerance is risk-averse (0.3).",
        "Risk tolerance is clearly risk-averse (0.3), and it may stay that way.",
        "Risk tolerance is definitely risk-averse (0.3).",
        "Risk tolerance may be risk-averse (0.3), a strongly held pattern.",
    ],
)
def test_g_a_certain_sounding_reply_is_rejected(text):
    rejected("low_confidence", text, "low confidence")


def test_g_adequate_confidence_traits_need_no_hedging():
    traits = prepare_traits(profile("low_confidence"))
    assert validate_description("The outlook is future-focused (0.8). Other traits are left out.", traits)


def test_g_a_rejected_certain_reply_is_corrected_on_retry():
    bad = reply("Risk tolerance is risk-averse (0.3).")
    good = reply("Risk tolerance may be risk-averse (0.3), an early signal. Other traits are left out.")
    client = FakeChatClient([bad, good])
    result = describe(client, profile("low_confidence"))
    assert result.text.startswith("Risk tolerance may")
    assert client.call_count == 2
    feedback = client.calls[1]["messages"][-1]["content"]
    assert "rejected" in feedback and "tentative" in feedback


# --- H: null / missing scores --------------------------------------------------


def test_h_null_scores_are_sent_without_a_tendency():
    client, result = run("null_scores")
    sent = json.loads(client.calls[0]["messages"][1]["content"])["traits"]
    assert [(t["trait_id"], t["score"], t["confidence_level"]) for t in sent] == [
        ("T01", 0.4, "adequate"),
        ("T02", None, "none"),
        ("T04", None, "none"),
    ]
    assert "not enough information" in result.text


def test_h_missing_traits_are_not_sent():
    client, _ = run("null_scores")
    assert "T03" not in client.calls[0]["messages"][1]["content"]


@pytest.mark.parametrize(
    "text",
    [
        "Risk tolerance is risk-averse (0.4). Time horizon is future-focused.",
        "Risk tolerance is risk-averse (0.4). Decisiveness speed is established.",
    ],
)
def test_h_a_null_score_described_as_established_is_rejected(text):
    rejected("null_scores", text, "no score")


def test_h_a_null_score_with_a_number_is_rejected():
    rejected("null_scores", "Time horizon has no score yet, about 0.9.", "number")


# --- I: empty / insufficient ---------------------------------------------------


@pytest.mark.parametrize("data", [{}, [], profile("empty")])
def test_i_an_empty_profile_returns_the_fixed_sentence_without_the_model(data):
    client = FakeChatClient(["unused"])
    result = describe(client, data)
    assert result.text == EMPTY_PROFILE_TEXT
    assert not result.used_model
    assert result.prompt_sha256 is None
    assert client.call_count == 0


def test_i_the_fixed_sentence_itself_passes_the_validator():
    assert validate_description(EMPTY_PROFILE_TEXT, prepare_traits({}))


# --- J: errors and invalid replies ---------------------------------------------


@pytest.mark.parametrize(
    "raw",
    ["", "not json", "[]", '{"text": "hi"}', '{"description": 5}', '{"description": "x", "n": 1}'],
)
def test_j_invalid_replies_raise_an_output_error_without_fabricated_text(raw):
    client = FakeChatClient([raw, raw])
    with pytest.raises(DescriberOutputError) as info:
        describe(client, profile("sufficient"))
    assert isinstance(info.value, ValueError) and isinstance(info.value, DescriberError)
    assert client.call_count == 2


def test_j_retries_zero_means_a_single_call():
    client = FakeChatClient(["nope", "nope"])
    with pytest.raises(DescriberOutputError):
        describe(client, profile("sufficient"), retries=0)
    assert client.call_count == 1


def test_j_a_client_error_is_not_turned_into_text():
    class Broken:
        def complete(self, messages, *, temperature=None, max_tokens=None):
            raise RuntimeError("api down")

    with pytest.raises(RuntimeError):
        describe(Broken(), profile("sufficient"))


@pytest.mark.parametrize(
    "bad", [{"T01": {"score": 1.5, "confidence": 0.5}}, {"T01": {"score": "0.3", "confidence": 0.5}},
            {"T01": {"score": 0.3, "confidence": -1}}]
)
def test_invalid_profile_values_are_refused_before_calling_the_model(bad):
    client = FakeChatClient(["unused"])
    with pytest.raises((TypeError, ValueError)):
        describe(client, bad)
    assert client.call_count == 0


def test_invalid_retries_are_refused():
    with pytest.raises(ValueError):
        describe(FakeChatClient(["unused"]), profile("sufficient"), retries=-1)


def test_a_given_prompt_is_used_and_reported():
    loaded = load_prompt("describer")
    client = FakeChatClient([reply(FIXTURES["sufficient"]["reply"])])
    result = describe(client, profile("sufficient"), prompt=loaded)
    assert client.calls[0]["messages"][0]["content"] == loaded.text
    assert result.prompt_sha256 == loaded.sha256


def test_the_module_has_no_storage_or_network_imports():
    source = Path(describer.__file__).read_text("utf-8")
    for forbidden in ("storage", "sqlite", "requests", "httpx", "groq"):
        assert forbidden not in source


# --- sentence count ------------------------------------------------------------

ONE = "Risk tolerance leans risk-averse (0.22)."


def sentences(n, decimals=True):
    parts = [ONE] if decimals else ["Risk tolerance leans risk-averse."]
    fillers = ["Other traits are left out.", "Nothing else is stated.",
               "No more is added.", "That is all.", "End of text.", "Done here."]
    parts += fillers[: n - 1]
    return " ".join(parts[:n])


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_two_to_five_sentences_are_accepted(n):
    assert validate_description(sentences(n), prepare_traits(profile("sufficient")))


@pytest.mark.parametrize("n", [1, 6, 7])
def test_one_or_six_or_more_sentences_are_rejected(n):
    rejected("sufficient", sentences(n), "sentences")


def test_a_one_sentence_reply_is_retried_then_rejected():
    one = reply(ONE)
    client = FakeChatClient([one, one])
    with pytest.raises(DescriberOutputError) as info:
        describe(client, profile("sufficient"))
    assert "2 to 5 sentences" in str(info.value)
    assert client.call_count == 2


def test_decimals_are_not_sentence_boundaries():
    # One sentence with three decimals: still one sentence, so it is rejected.
    one = "Risk tolerance is 0.22, time horizon 0.74 and locus 0.5 in total."
    rejected("sufficient", one, "found 1")
    # Two sentences with decimals count as exactly two.
    two = "Risk tolerance is 0.22 and time horizon 0.74. Locus of priority is 0.5."
    assert validate_description(two, prepare_traits(profile("sufficient")))


def test_question_and_exclamation_marks_end_sentences():
    text = "Risk tolerance leans risk-averse (0.22)! Other traits are left out?"
    assert validate_description(text, prepare_traits(profile("sufficient")))


@pytest.mark.parametrize("sep", ["\n", "\n\n"])
def test_more_than_one_paragraph_is_rejected(sep):
    text = f"Risk tolerance leans risk-averse (0.22).{sep}Other traits are left out."
    rejected("sufficient", text, "one paragraph")


def test_tentative_and_null_checks_still_work_with_the_sentence_count():
    rejected(
        "low_confidence",
        "Risk tolerance is risk-averse (0.3). The outlook is future-focused (0.8).",
        "low confidence",
    )
    rejected(
        "null_scores",
        "Risk tolerance is risk-averse (0.4). Time horizon is future-focused.",
        "no score",
    )


# --- confidence levels ---------------------------------------------------------


def test_the_threshold_is_a_provisional_choice_documented_in_the_module():
    doc = describer.__doc__
    assert "PROVISIONAL" in doc and "PROPOSED" in doc
    assert "approved" in doc


def test_low_adequate_and_missing_confidence():
    traits = prepare_traits(
        {
            "T01": {"score": 0.3, "confidence": 0.49},
            "T02": {"score": 0.3, "confidence": 0.5},
            "T03": {"score": 0.3, "confidence": None},
            "T04": {"score": None, "confidence": None},
        }
    )
    assert [t.low_confidence for t in traits[:3]] == [True, False, True]
    sent = describer.build_payload(traits)["traits"]
    assert [t["confidence_level"] for t in sent] == ["low", "adequate", "low", "none"]


def test_missing_confidence_requires_tentative_wording():
    traits = prepare_traits({"T01": {"score": 0.3, "confidence": None}})
    with pytest.raises(DescriberOutputError):
        validate_description("Risk tolerance is risk-averse (0.3). Nothing else.", traits)
    assert validate_description(
        "Risk tolerance may be risk-averse (0.3). Nothing else is described.", traits
    )


def test_the_length_limit_is_provisional_in_the_module():
    assert MAX_DESCRIPTION_CHARS == 600
    assert "PROVISIONAL" in describer.__doc__

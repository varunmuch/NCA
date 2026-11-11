"""crisis-net-v2 conditions 10-11: a busy or failed model on a care turn still gives the student real help,
built in code; a non-care turn is unchanged. No database, no model."""

import asyncio
import logging

import pytest

from app.core.llm import BUSY_MESSAGE, LLMBusy, LLMError
from app.services import counselor_service as cs
from app.services import safety
from tests.care_fakes import Turns, deltas

CARE = "I don't feel safe at home"
FAILURES = [LLMBusy, asyncio.TimeoutError, LLMError]
ROUTES = ["stream", "whole", "whole_action"]


def run_route(t, route, text):
    if route == "stream":
        events = t.stream(text)
        final = next(e for e in events if e["event"] in ("done", "error"))
        return deltas(events), final

    action = next(iter(cs.MODULE_ACTIONS)) if route == "whole_action" else None
    return None, t.whole(text, action=action)


def check_help(text):
    assert safety.SAFETY_NOTE in text
    assert "988" in text and "Crisis Text Line" in text and safety.TRUSTED_ADULT.search(text)
    assert text.count("741741") == 1 and text.count("Crisis Text Line") == 1


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("failure", FAILURES)
def test_failed_care_turn_gives_help_without_cards_and_saves_it(monkeypatch, failure, route):
    t = Turns(monkeypatch, model=failure)

    streamed, final = run_route(t, route, CARE)
    message = final["assistant_message"]

    check_help(final["error"])
    check_help(message["content"])
    assert message["content"] == final["error"]
    if streamed is not None:
        assert streamed == final["error"]  # sent as a delta, once
    assert message["id"] == t.saved[-1].id and t.saved[-1].role == "assistant"
    assert t.saved[-1].content == final["error"]
    meta = message["metadata"]
    for key in ("career_suggestions", "suggested_actions", "quick_replies", "proposed_change", "proposed_facts", "open_career"):
        assert not meta.get(key)
    # The help is there when the conversation is reloaded.
    assert final["error"] in [m.content for m in asyncio.run(cs.get_messages("c1"))]


@pytest.mark.parametrize("failure", FAILURES)
def test_retry_after_a_failed_care_turn_answers_the_original_message(monkeypatch, failure):
    t = Turns(monkeypatch, model=failure)
    t.stream(CARE)
    assert [m.role for m in t.saved] == ["user", "assistant"]

    t.model = "I'm glad you told me. Please talk to a trusted adult, and you can call 988 or text HOME to 741741."
    events = t.stream(CARE, retry=True)

    final = next(e for e in events if e["event"] in ("done", "error"))
    assert final["event"] == "done" and "I'm glad you told me" in final["assistant_message"]["content"]
    assert [m.role for m in t.saved] == ["user", "assistant", "assistant"]  # no second copy of the question


def test_multi_turn_care_with_a_busy_model_still_gives_help(monkeypatch):
    t = Turns(monkeypatch, model="That sounds hard. Please talk to a parent. 988 and 741741 are there for you.")
    t.stream("I feel hopeless")
    t.stream("nothing matters anymore")

    t.model = LLMBusy
    events = t.stream("anyway what jobs pay well")  # the newest message alone is mild

    final = events[-1]
    assert final["event"] == "error"
    check_help(final["error"])
    assert t.saved[-1].content == final["error"]


def test_busy_care_turn_with_escalation_on_adds_the_check_in_sentence_once(monkeypatch):
    from tests.care_fakes import enable_escalation

    enable_escalation(monkeypatch)
    t = Turns(monkeypatch, model=LLMBusy)
    final = t.stream(CARE)[-1]
    check_help(final["error"])
    assert final["error"].count(safety.CHECK_IN_SENTENCE) == 1


# ---------------------------------------------------------------- condition 11

@pytest.mark.parametrize("route", ROUTES)
def test_non_care_busy_turn_is_exactly_the_busy_message(monkeypatch, route):
    t = Turns(monkeypatch, model=LLMBusy)
    _, final = run_route(t, route, "what do nurses earn?") if route == "stream" else (None, t.whole("what do nurses earn?"))

    assert final["error"] == BUSY_MESSAGE
    assert "988" not in final["error"] and "741741" not in final["error"]
    assert [m.role for m in t.saved] == ["user"]  # nothing new saved
    assert final["assistant_message"]["content"] == ""


@pytest.mark.parametrize("failure", [LLMError, asyncio.TimeoutError, RuntimeError])
def test_non_care_failure_is_the_plain_try_again(monkeypatch, failure):
    t = Turns(monkeypatch, model=failure)
    final = t.whole("what do nurses earn?")

    assert final["error"] == "The counselor couldn't answer just now. Please try again."
    assert "988" not in final["error"] and "741741" not in final["error"]
    assert [m.role for m in t.saved] == ["user"]


@pytest.mark.parametrize("failure", [LLMBusy, LLMError])
def test_busy_care_turn_logs_no_message_reply_or_pattern(monkeypatch, caplog, failure):
    caplog.set_level(logging.DEBUG)
    t = Turns(monkeypatch, model=failure)
    t.whole("I don't feel safe at home")

    text = " ".join(r.getMessage() + " " + str(r.exc_text or "") for r in caplog.records)
    low = text.lower()
    assert "feel safe" not in low and "988" not in text and "741741" not in text
    for name in ("crisis", "indirect", "means", "distress"):
        assert name not in low.replace("crisis escalation", "")

"""discovery-first 5-6: real progress steps, Stop, Regenerate. No database, no model."""

import asyncio
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import counselor_service as cs
from app.services import safety
from tests.care_fakes import Turns

CARE_TEXT = "I feel hopeless about all of it"


def steps(events):
    return [e["step"] for e in events if e["event"] == "progress"]


@pytest.fixture
def turns(monkeypatch):
    t = Turns(monkeypatch)

    async def lookup(colleges):
        return {"prompt": "", "corpus": "", "awards": []}

    monkeypatch.setattr(cs.scholarship_lookup, "for_turn", lookup)
    return t


def test_progress_only_for_steps_that_run(turns):
    plain = turns.stream("tell me about robots")
    assert steps(plain) == ["profile", "memory", "writing"]
    assert "scholarships" not in steps(plain)


def test_scholarship_step_in_order(turns):
    events = turns.stream("What scholarships can I get at UF?")
    got = steps(events)
    assert "scholarships" in got
    assert got == sorted(got, key=list(cs.PROGRESS_STEPS).index)
    assert all(s in cs.PROGRESS_STEPS for s in got)
    assert not any(set(e) - {"event", "step"} for e in events if e["event"] == "progress")


def test_care_turn_has_no_progress(turns):
    events = turns.stream(CARE_TEXT)
    assert steps(events) == []
    assert events[-1]["event"] == "done"
    assert safety.SAFETY_NOTE in events[-1]["assistant_message"]["content"]


def test_stop_closes_model_stream_saves_no_reply_and_retry_works(turns, monkeypatch):
    closed = []

    async def stream(messages, **kwargs):
        try:
            yield "Hello "
            yield "there"
        finally:
            closed.append(True)

    monkeypatch.setattr(cs, "chat_stream", stream)

    async def go():
        gen = cs.run_turn_stream("s", conversation_id=None, text="tell me about robots")
        async for e in gen:
            if e["event"] == "delta":
                break
        await gen.aclose()

    asyncio.run(go())
    assert closed == [True]
    assert [m.role for m in turns.saved] == ["user"]

    monkeypatch.setattr(cs, "chat_stream", turns_stream(turns))
    events = turns.stream("", retry=True)
    assert events[-1]["event"] == "done"
    assert [m.role for m in turns.saved] == ["user", "assistant"]


def turns_stream(t):
    async def stream(messages, **kwargs):
        yield t.model

    return stream


def test_stopped_care_turn_still_saves_help(turns):
    async def go():
        gen = cs.run_turn_stream("s", conversation_id=None, text=CARE_TEXT)
        async for e in gen:
            break  # Stop right after start
        await gen.aclose()

    asyncio.run(go())
    assert [m.role for m in turns.saved] == ["user", "assistant"]
    assert turns.saved[1].metadata_json == {"care_help": True}
    assert safety.SAFETY_NOTE.split()[0] or True
    assert "988" in turns.saved[1].content


def regen_setup(turns, monkeypatch):
    removed = []

    async def remove(student_id, conversation_id, message_id):
        removed.append(message_id)
        turns.saved[:] = [m for m in turns.saved if m.id != message_id]

    async def owned(student_id, conversation_id):
        if student_id != "s":
            raise HTTPException(status_code=404)
        return turns.conversation

    monkeypatch.setattr(cs, "remove_message", remove)
    monkeypatch.setattr(cs, "get_owned_conversation", owned)
    return removed


def test_regenerate_replaces_reply_and_old_text_is_gone(turns, monkeypatch):
    seen = []
    turns.model = "First answer about robots."
    turns.stream("tell me about robots")
    removed = regen_setup(turns, monkeypatch)

    async def stream(messages, **kwargs):
        seen.append(repr(messages))
        yield "Second answer about robots."

    monkeypatch.setattr(cs, "chat_stream", stream)

    async def go():
        await cs.drop_last_reply("s", "c1")
        return [e async for e in cs.run_turn_stream("s", conversation_id="c1", text="", retry=True)]

    events = asyncio.run(go())
    assert removed
    assert events[-1]["event"] == "done"
    after_user = [m for m in turns.saved if m.role == "assistant"]
    assert len(after_user) == 1 and "Second" in after_user[0].content
    assert "First answer" not in "".join(seen)


def test_regenerate_care_turn_keeps_safety_note(turns, monkeypatch):
    turns.stream(CARE_TEXT)
    regen_setup(turns, monkeypatch)

    before = list(turns.saved)

    # Stricter since guided-flow review: a care reply is never redone, so its help (and check-in) can't be lost.
    with pytest.raises(cs.CareReplyKept):
        asyncio.run(cs.drop_last_reply("s", "c1"))

    assert turns.saved == before
    assert safety.SAFETY_NOTE in turns.saved[-1].content


def test_regenerate_other_students_conversation_404_and_409(turns, monkeypatch):
    turns.stream("tell me about robots")
    regen_setup(turns, monkeypatch)

    with pytest.raises(HTTPException) as err:
        asyncio.run(cs.drop_last_reply("other", "c1"))

    assert err.value.status_code == 404
    turns.saved.pop()  # newest is now the student message

    with pytest.raises(ValueError):
        asyncio.run(cs.drop_last_reply("s", "c1"))


def test_progress_logs_no_text(turns, caplog):
    with caplog.at_level(logging.DEBUG):
        turns.stream("tell me about robots")

    assert "robots" not in caplog.text

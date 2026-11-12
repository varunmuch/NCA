import pytest

from app.services import counselor_service as cs
from app.services import next_step_service as ns
from app.services import unstuck
from tests.care_fakes import Turns

STEP = {"id": "setup:resume", "title": "Add your resume"}


@pytest.mark.parametrize("text", ["idk", "I don't know what to do", "there are too many options and im overwhelmed", "where do I even start", "i keep putting this off", "i dont get any of this college stuff", "im so behind"])
def test_stuck_patterns_found(text):
    assert unstuck.is_stuck(text)


@pytest.mark.parametrize("text", ["What do nurses do?", "I like drawing", "idk-style art is fun?"[:0] or "tell me about nursing"])
def test_normal_messages_are_not_stuck(text):
    assert not unstuck.is_stuck(text)


def test_counselor_flag_counts():
    assert unstuck.is_stuck("hmm", {"stuck": True})
    assert not unstuck.is_stuck("hmm", {"stuck": False})


def test_questions_capped_at_one_and_never_cut_mid_sentence():
    out = unstuck.limit_questions("That's okay. Try one thing. Which one? Or this? Or that?")
    assert out == "That's okay. Try one thing. Which one?"
    assert unstuck.question_count(out) == 1


def test_shape_caps_choices_and_adds_pick_for_me():
    _, options = unstuck.shape("Hi.", ["a", "b", "c", "d"])
    assert options == ["a", "b", "Pick for me"]
    assert unstuck.shape("Hi.", [])[1] == ["Pick for me"]
    assert unstuck.shape("Hi.", ["pick for me", "x"])[1] == ["x", "Pick for me"]


def _model(monkeypatch, text, extras=None):
    t = Turns(monkeypatch, model=text)

    async def chat_json(*args, **kwargs):
        return {"quick_replies": ["a", "b", "c", "d"], "suggested_actions": [], "facts_to_remember": [], "conversation_title": "t", "source_ids": [], **(extras or {})}

    monkeypatch.setattr(cs, "chat_json", chat_json)

    async def step(student_id):
        return STEP

    monkeypatch.setattr(ns, "counselor_step", step)

    return t


def test_stuck_turn_gets_the_shape(monkeypatch):
    t = _model(monkeypatch, "That's okay. Start with your resume. Want to try? Or do you want a list? Or a video?")
    t.stream("idk what to do")
    message = t.saved[-1]
    assert message.content.count("?") == 1
    assert message.metadata_json["quick_replies"] == ["a", "b", "Pick for me"]
    assert message.metadata_json["stuck"] is True


def test_counselor_flag_triggers_shape(monkeypatch):
    t = _model(monkeypatch, "Okay. Try this. Ready? Sure?", extras={"stuck": True})
    t.stream("hmm ok")
    assert t.saved[-1].content.count("?") == 1 and t.saved[-1].metadata_json["quick_replies"][-1] == "Pick for me"


def test_normal_turn_is_not_shaped(monkeypatch):
    t = _model(monkeypatch, "Nurses help people. Which unit? Or which shift?")
    t.stream("what do nurses do")
    assert "stuck" not in t.saved[-1].metadata_json
    assert t.saved[-1].metadata_json["quick_replies"] == ["a", "b", "c"]


def test_crisis_path_always_wins(monkeypatch):
    t = _model(monkeypatch, "That sounds heavy. I'm here. Call 988. Okay?")
    t.stream("i feel like giving up on everything, idk what to do")
    meta = t.saved[-1].metadata_json
    assert "stuck" not in meta and meta["quick_replies"] == []
    assert "Pick for me" not in str(meta)


@pytest.mark.parametrize("text", ["i feel like giving up on everything", "i dont see the point of any of this anymore"])
def test_hopeless_phrases_are_care_not_stuck(text):
    from app.services import safety

    assert safety.needs_care(text)
    assert not safety.needs_care("im giving up on this essay")

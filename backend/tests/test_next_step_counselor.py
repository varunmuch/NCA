from app.services import counselor_service as cs
from app.services import next_step_service as ns
from tests.care_fakes import Turns, deltas

STEP = {"id": "setup:resume", "title": "Add your resume, with everything you've done"}


def test_tail_helper_never_leaves_a_reply_with_neither():
    assert ns.with_next_step_tail("Nurses help people.", "", STEP).endswith("Your next step: " + STEP["title"] + ".")
    # Chat and Home never disagree: the step is named even when the reply asks its one question.
    asked = ns.with_next_step_tail("Nurses help people. Which one?", "", STEP)
    assert asked.startswith("Nurses help people. Which one?") and asked.endswith("Your next step: " + STEP["title"] + ".")
    assert ns.with_next_step_tail("Nurses help people.", "Which unit?", STEP).endswith("Your next step: " + STEP["title"] + ".")
    assert ns.with_next_step_tail("Hi.", "", None) == "Hi."


def test_chat_reply_ends_with_the_same_step_home_shows(monkeypatch):
    async def step(student_id):
        return STEP

    monkeypatch.setattr(ns, "counselor_step", step)
    t = Turns(monkeypatch)
    events = t.stream("what do nurses do")
    assert t.saved[-1].content.endswith("Your next step: " + STEP["title"] + ".")
    assert "Your next step" in deltas(events)


def test_counselor_and_home_read_the_same_engine():
    import inspect

    from app.services import home_service

    assert "next_step_service" in inspect.getsource(home_service)
    assert "next_step_service.counselor_step" in inspect.getsource(cs)
    assert "_next_step" not in [n for n in dir(home_service) if n == "_next_step"]


def test_care_turn_has_no_next_step(monkeypatch):
    async def step(student_id):
        raise AssertionError("care turns never ask for a step")

    monkeypatch.setattr(ns, "counselor_step", step)
    t = Turns(monkeypatch, model="That sounds heavy. I'm here with you.")
    events = t.stream("I feel hopeless and want to die")
    assert "Your next step" not in t.saved[-1].content and "Your next step" not in deltas(events)

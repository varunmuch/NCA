"""discovery-first 7: confirm cards are built in code, never on care turns, and next-step choosing is owned. No database, no model."""

import asyncio
from types import SimpleNamespace

import pytest

from app.services import confirm_cards, next_step_service as ns
from tests.care_fakes import Turns

STEP = {"id": "setup:quiz", "kind": "setup", "title": "Take the interest quiz", "why": "w", "how": ["a"], "minutes": 10, "done_when": "d", "href": "/quiz", "cta": "Go"}


def test_goal_card_names_catalog_title_and_profile_untouched():
    card = confirm_cards.build("I want to be a nurse", "Sounds good.", "Teachers", None)
    assert card == {"kind": "goal", "slug": "registered-nurses", "title": "Registered Nurses", "previous": "Teachers"}


def test_no_card_when_goal_already_set_or_unknown():
    assert confirm_cards.build("I want to be a nurse", "ok", "Registered Nurses", None) is None
    assert confirm_cards.build("I like art", "ok", "", None) is None


def test_next_step_card_only_when_reply_names_step():
    reply = "Here you go.\n\nYour next step: Take the interest quiz."
    card = confirm_cards.build("what should I do next?", reply, "", STEP)
    assert card["kind"] == "next_step" and card["step"]["title"] == "Take the interest quiz"
    assert confirm_cards.build("what should I do next?", "No step here.", "", STEP) is None
    assert confirm_cards.build("tell me about robots", reply, "", STEP) is None


def test_care_turn_has_no_card(monkeypatch):
    t = Turns(monkeypatch)
    events = t.stream("I feel hopeless about all of it, I want to be a nurse")
    assert "confirm_card" not in events[-1]["assistant_message"]["metadata"]


def test_chat_turn_carries_card_in_metadata(monkeypatch):
    t = Turns(monkeypatch)

    async def no_page(phrase):
        return {}

    monkeypatch.setattr(confirm_cards.career_expansion, "ensure_career", no_page)
    events = t.stream("I want to be a nurse")
    assert events[-1]["assistant_message"]["metadata"]["confirm_card"]["title"] == "Registered Nurses"


class FakeMessages:
    def __init__(self):
        self.rows = {}

    def install(self, monkeypatch):
        async def owned(student_id, message_id):
            m = self.rows.get(message_id)
            return m if m and m.student_id == student_id and m.role == "assistant" else None

        async def chosen_messages(student_id, db=None):
            return [m for m in self.rows.values() if m.student_id == student_id and "chosen" in m.metadata_json]

        async def set_chosen(student_id, message_id):
            for m in await chosen_messages(student_id):
                m.metadata_json.pop("chosen")
            if message_id is not None:
                self.rows[message_id].metadata_json["chosen"] = True

        async def candidates(student_id, **kw):
            c = await ns.chosen_step(student_id)
            return [c] if c else []

        async def events(student_id):
            return []

        monkeypatch.setattr(ns, "_owned_message", owned)
        monkeypatch.setattr(ns, "_chosen_messages", chosen_messages)
        monkeypatch.setattr(ns, "_set_chosen", set_chosen)
        monkeypatch.setattr(ns, "candidates_for", candidates)
        monkeypatch.setattr(ns, "_load_events", events)


def test_choose_and_undo_next_step(monkeypatch):
    fake = FakeMessages()
    fake.install(monkeypatch)
    card = confirm_cards.next_step_card("what should I do next?", "Your next step: Take the interest quiz.", STEP)
    fake.rows[7] = SimpleNamespace(id=7, student_id="a", role="assistant", metadata_json={"confirm_card": card})

    result = asyncio.run(ns.choose("a", 7))
    assert result["primary"]["id"] == "chat:7" and result["primary"]["title"] == "Take the interest quiz"

    with pytest.raises(LookupError):
        asyncio.run(ns.choose("b", 7))  # someone else's message

    after = asyncio.run(ns.unchoose("a"))
    assert after["primary"]["id"] != "chat:7"


def test_route_ignores_body_student_id():
    from app.api.student_routes import ChosenStep

    assert not hasattr(ChosenStep(message_id=1, student_id="evil"), "student_id")


def test_route_returns_404_for_another_students_or_missing_message(monkeypatch):
    from fastapi import HTTPException

    from app.api import student_routes

    async def not_owned(student_id, message_id):
        return None

    monkeypatch.setattr(ns, "_owned_message", not_owned)
    with pytest.raises(HTTPException) as err:
        asyncio.run(student_routes.choose_next_step(student_routes.ChosenStep(message_id=999), student_id="a"))
    assert err.value.status_code == 404

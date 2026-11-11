"""
A fake counselor turn for crisis-net-v2 tests: no database, no model. Messages are kept in memory,
the model is a function that returns text or raises, and escalation uses an in-memory store.
"""

import asyncio
from datetime import datetime
from types import SimpleNamespace

from app.core import config
from app.services import counselor_service as cs
from app.services import escalation_service


class FakeEscalationStore:
    """Same methods as escalation_service.SqlStore, in memory. Every read is per student."""

    def __init__(self):
        self.enabled_state: tuple[bool, datetime | None] | None = None
        self.turns: list[tuple[str, datetime]] = []
        self.notices: list[dict] = []

    async def state(self):
        return self.enabled_state

    async def set_state(self, enabled, at):
        self.enabled_state = (enabled, at if at is not None else (self.enabled_state or (False, None))[1])

    async def add_care_turn(self, student_id, at):
        self.turns.append((student_id, at))

    async def last_care_turn(self, student_id):
        times = [at for sid, at in self.turns if sid == student_id]
        return max(times) if times else None

    async def count_care_turns(self, student_id, since):
        return sum(1 for sid, at in self.turns if sid == student_id and at >= since)

    async def has_open_notice(self, student_id):
        return any(n["student_id"] == student_id and n["acknowledged_at"] is None for n in self.notices)

    async def last_acknowledged(self, student_id):
        times = [n["acknowledged_at"] for n in self.notices if n["student_id"] == student_id and n["acknowledged_at"]]
        return max(times) if times else None

    async def close_open_notices(self, student_id, at):
        for n in self.notices:
            if n["student_id"] == student_id and n["acknowledged_at"] is None:
                n["acknowledged_at"] = at

    async def create_notice(self, student_id, at):
        if await self.has_open_notice(student_id):
            return False  # the partial unique index
        self.notices.append({"id": len(self.notices) + 1, "student_id": student_id, "created_at": at, "acknowledged_at": None})
        return True


class Turns:
    """Patches counselor_service so run_turn_stream / run_turn run end to end on fakes."""

    def __init__(self, monkeypatch, model="Here is a normal answer about careers."):
        self.saved: list[SimpleNamespace] = []
        self.model = model  # text to stream, or an exception instance/class to raise
        self.model_calls = 0
        self.store = FakeEscalationStore()
        self.conversation = SimpleNamespace(id="c1", title=cs.DEFAULT_TITLE)
        monkeypatch.setattr(escalation_service, "SqlStore", lambda: self.store)

        async def get_conv(*args, **kwargs):
            return self.conversation

        async def add_message(student_id, conversation_id, role, content, metadata=None):
            message = SimpleNamespace(id=len(self.saved) + 1, role=role, content=content, metadata_json=metadata or {}, created_at=None)
            self.saved.append(message)
            return message

        async def get_messages(conversation_id, *, limit=None):
            return list(self.saved if limit is None else self.saved[-limit:])

        async def build_context(*args, **kwargs):
            return {"name": "", "profile": {}, "facts": [], "profile_text": "", "documents_text": "", "past_text": "",
                    "plan_text": "", "conversation_summary": "", "candidates_text": "", "candidates": [], "turns": [], "signals": 5}

        async def stream(messages, **kwargs):
            self.model_calls += 1

            if isinstance(self.model, BaseException) or (isinstance(self.model, type) and issubclass(self.model, BaseException)):
                raise self.model

            yield self.model

        async def extras(*args, **kwargs):
            return {"suggested_actions": ["build_plan"], "quick_replies": ["a"], "facts_to_remember": [], "conversation_title": "t", "source_ids": []}

        async def nothing(*args, **kwargs):
            return []

        async def extract(*args, **kwargs):
            return {}, []

        async def build_record(*args, **kwargs):
            return {}

        async def profile(*args, **kwargs):
            return {}

        def needs_for(*args, **kwargs):
            return None

        for name, value in {
            "get_owned_conversation": get_conv, "create_conversation": get_conv, "add_message": add_message,
            "get_messages": get_messages, "build_context": build_context, "chat_stream": stream, "chat_json": extras,
            "add_facts": nothing, "set_title_if_default": nothing, "get_profile_dict": profile,
            "message_to_dict": lambda m: {"id": m.id, "role": m.role, "content": m.content, "metadata": m.metadata_json},
        }.items():
            monkeypatch.setattr(cs, name, value)

        monkeypatch.setattr(cs.record_updates, "extract", extract)
        monkeypatch.setattr(cs.student_record, "build_record", build_record)
        monkeypatch.setattr(cs.info_needs, "needs_for", needs_for)
        monkeypatch.setattr(cs, "_carry_out", nothing)

    def stream(self, text, **kwargs):
        async def go():
            return [e async for e in cs.run_turn_stream("s", conversation_id="c1" if self.saved else None, text=text, **kwargs)]

        return asyncio.run(go())

    def whole(self, text, **kwargs):
        return asyncio.run(cs.run_turn("s", conversation_id="c1" if self.saved else None, text=text, **kwargs))


def deltas(events) -> str:
    return "".join(e["text"] for e in events if e["event"] == "delta")


def enable_escalation(monkeypatch, on=True, turns=3, days=7):
    monkeypatch.setattr(config.settings, "CRISIS_ESCALATION_ENABLED", on)
    monkeypatch.setattr(config.settings, "ESCALATION_CARE_TURNS", turns)
    monkeypatch.setattr(config.settings, "ESCALATION_WINDOW_DAYS", days)

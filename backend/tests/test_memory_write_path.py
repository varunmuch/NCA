"""Replies, summaries and facts are indexed inside student_scope, best effort, and a failure never reaches the chat."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from app.memory import service
from app.services import student_service
from tests.memory_fakes import World, install, message


@pytest.fixture
def world(monkeypatch):
    return install(monkeypatch, World())


def run(coro):
    return asyncio.run(coro)


def test_a_saved_reply_is_indexed_in_the_students_scope_and_queued_for_embedding(world):
    run(service.index_turn("s1", "c1", message(1, "I like marine biology"), message(2, "Sounds great", "assistant")))

    assert [c[:2] for c in world.calls] == [("add_turn", "s1"), ("enqueue", "s1")]
    assert world.calls[0][2:] == ("c1", 1, 2)
    assert world.chunks[0]["content"].startswith("Student: I like marine biology\nCounselor: Sounds great")
    assert world.chunks[0]["embedding"] is None  # embedding is the worker's job, not the reply's


def test_summary_refresh_calls_add_summary_in_scope(world):
    run(service.index_summary("s1", "c1", "Likes marine biology."))
    run(service.index_summary("s1", "c1", "   "))  # nothing to index

    assert [c[:2] for c in world.calls] == [("add_summary", "s1"), ("enqueue", "s1")]


def test_confirmed_fact_is_upserted_and_removed_fact_is_retired(world):
    run(service.index_fact("s1", 7, "Interests", "marine biology"))
    run(service.retire_fact("s1", 7))

    assert [c[:3] for c in world.calls] == [("upsert_fact", "s1", 7), ("enqueue", "s1", "embed_memory"), ("retire_fact", "s1", 7)]


def test_paused_memory_writes_nothing_and_queues_nothing(world):
    world.paused.add("s1")

    run(service.index_turn("s1", "c1", message(1, "hello there"), message(2, "hi", "assistant")))

    assert [c[0] for c in world.calls] == ["add_turn"] and world.chunks == []


def test_retention_window_blocks_writes_older_than_it(world):
    world.retention["s1"] = 30
    run(service.index_turn("s1", "c1", message(1, "hello there"), message(2, "hi", "assistant")))
    assert [c[0] for c in world.calls] == ["add_turn", "enqueue"]  # a fresh turn is inside any window

    assert run(service._within_retention(SimpleNamespace(), "s1", service._now().replace(year=2020))) is False


def test_failure_is_swallowed_and_logs_only_a_count_style_warning(world, caplog):
    secret = "my mother's name is Gertrude"
    world.fail["add_turn"] = RuntimeError(f"insert failed with parameters: {secret}")

    with caplog.at_level(logging.DEBUG):
        run(service.index_turn("s1", "c1", message(1, secret), message(2, secret, "assistant")))

    assert any("memory write skipped" in r.getMessage() and "RuntimeError" in r.getMessage() for r in caplog.records)
    assert secret not in caplog.text and "Gertrude" not in caplog.text


def test_a_slow_write_times_out_instead_of_holding_the_reply(world, monkeypatch):
    monkeypatch.setattr(service, "WRITE_TIMEOUT", 0.05)

    async def slow(*a, **k):
        await asyncio.sleep(1)

    monkeypatch.setattr(service.store, "add_turn", slow)
    run(service.index_turn("s1", "c1", message(1, "hello there"), message(2, "hi", "assistant")))  # returns, does not raise


def test_switched_off_memory_does_nothing(world, monkeypatch):
    monkeypatch.setenv("CIE_MEMORY", "0")
    run(service.index_turn("s1", "c1", message(1, "hello there"), message(2, "hi", "assistant")))
    assert world.calls == [] and world.scopes == []


# ---- wiring: the counselor and the fact flows call the service

class FakeSession:
    def __init__(self, fact):
        self.fact = fact

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, pk):
        return self.fact

    async def commit(self):
        pass

    async def delete(self, obj):
        pass


def fake_fact(status="suggested"):
    return SimpleNamespace(id=7, student_id="s1", category="interests", value="marine biology", status=status, source_type="chat",
                           source_id=None, source_excerpt="", created_at=None, updated_at=None)


def test_confirming_a_fact_indexes_it_and_dismissing_retires_it(world, monkeypatch):
    fact = fake_fact()
    monkeypatch.setattr(student_service, "AsyncSessionLocal", lambda: FakeSession(fact))

    run(student_service.update_fact("s1", 7, status="confirmed"))
    run(student_service.update_fact("s1", 7, status="dismissed"))
    run(student_service.delete_fact("s1", 7))

    names = [c[0] for c in world.calls]
    assert names == ["upsert_fact", "enqueue", "retire_fact", "retire_fact"]
    assert all(s == "s1" for s in world.scopes)


def test_counselor_indexes_the_turn_after_saving_the_reply(world, monkeypatch):
    from tests import test_counselor_stream as t

    order = []
    monkeypatch.setattr(t.cs.memory_service, "index_turn", lambda *a, **k: _record(order, "index", a))
    monkeypatch.setattr(t.cs.memory_service, "record_recall", lambda *a, **k: _record(order, "recall", a))
    monkeypatch.setattr(t.cs, "chat_stream", t.stream_of("Short reply."))

    async def extras(*a, **k):
        return {}

    monkeypatch.setattr(t.cs, "chat_json", extras)
    saved = []
    _fake_turn(monkeypatch, t, saved)
    events = t.collect(text="I like marine biology")

    assert events[-1]["event"] == "done"
    assert order == ["recall", "index"]


async def _record(order, name, args):
    order.append(name)


def _fake_turn(monkeypatch, t, saved):
    conversation = SimpleNamespace(id="c1", title=t.cs.DEFAULT_TITLE)

    async def get_owned(student_id, cid):
        return conversation

    async def create(student_id):
        return conversation

    async def add_message(student_id, cid, role, content, metadata=None):
        saved.append(role)
        return SimpleNamespace(id=len(saved), role=role, content=content, metadata_json=metadata or {}, created_at=None)

    async def build_context(*a, **k):
        return dict(t.CONTEXT)

    async def noop(*a, **k):
        return []

    for name, value in {"get_owned_conversation": get_owned, "create_conversation": create, "add_message": add_message,
                        "build_context": build_context, "add_facts": noop, "set_title_if_default": noop,
                        "message_to_dict": lambda m: {"id": m.id}}.items():
        monkeypatch.setattr(t.cs, name, value)

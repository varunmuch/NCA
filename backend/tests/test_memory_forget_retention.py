"""
Forgetting sticks, and retention is honoured, without a database or a model.

A small in-memory stand-in for the session answers the few statements the store runs, so the
REAL store code (tombstones, forget, forget_all, add_turn/add_summary/upsert_fact) is exercised
by the REAL backfill and the live write path.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.memory import service, store, worker
from app.services import job_queue
from scripts import backfill_memory as bf

SECRET = "something I asked you to forget"
NOW = datetime.now(UTC)


class Result:
    def __init__(self, rows):
        self.rows = rows

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows

    def scalar_one(self):
        return self.rows[0][0]


class FakeDB:
    """Chunks and events for ONE student; answers the statements store.py sends, by their text."""

    def __init__(self):
        self.chunks: dict[int, dict] = {}
        self.events: list[tuple] = []
        self.statements: list[tuple[str, dict]] = []
        self.next_id = 1

    async def execute(self, stmt, params=None):
        sql, params = " ".join(str(stmt).split()), params or {}
        self.statements.append((sql, params))

        if "SELECT enabled FROM memory_settings" in sql:
            return Result([(True,)])
        if "SELECT detail FROM memory_events" in sql:
            return Result([(json.loads(d),) for e, d in self.events if e == "forgotten"])
        if "INSERT INTO memory_events" in sql:
            self.events.append((params["e"], params["d"]))
            return Result([])
        if "INSERT INTO memory_chunks" in sql:
            if any(c["h"] == params["h"] for c in self.chunks.values()):
                return Result([])
            cid, self.next_id = self.next_id, self.next_id + 1
            self.chunks[cid] = {**params, "id": cid}
            return Result([(cid,)])
        if "SELECT id FROM memory_chunks WHERE student_id" in sql:
            return Result([(c["id"],) for c in self.chunks.values() if c["h"] == params["h"]][:1])
        if sql.startswith("UPDATE memory_chunks"):
            return Result([])
        if sql.startswith("DELETE FROM memory_chunks WHERE id"):
            c = self.chunks.pop(params["id"], None)
            return Result([(c["t"], c["c"], c["fm"], c["lm"], c["f"])] if c else [])
        if sql.startswith("WITH d AS"):
            n = len(self.chunks)
            self.chunks.clear()
            return Result([(n,)])
        raise AssertionError(f"unexpected statement: {sql[:80]}")


@pytest.fixture
def fake(monkeypatch):
    db, enqueued = FakeDB(), []

    @asynccontextmanager
    async def scope(factory, student_id):
        yield db

    async def enqueue(d, kind, sid, payload=None):
        enqueued.append(sid)

    async def days(d, sid):
        return None

    monkeypatch.setattr(store, "student_scope", scope)
    monkeypatch.setattr(job_queue, "enqueue", enqueue)
    monkeypatch.setattr(job_queue, "wake", lambda: None)
    monkeypatch.setattr(service, "_retention_days", days)
    monkeypatch.setattr(bf.memory_service, "_retention_days", days)
    monkeypatch.setenv("CIE_MEMORY", "1")
    return db


def history(turn_count=2, age=timedelta(days=1)):
    """Turns 1-2, 11-12 ... of conversation c1, a summary and a confirmed fact."""
    return bf.StudentItems(
        turns=[{"conversation_id": "c1", "first_id": 10 * i + 1, "last_id": 10 * i + 2, "question": f"q{i} {SECRET}", "reply": "ok", "at": NOW - age}
               for i in range(turn_count)],
        summaries=[{"conversation_id": "c1", "text": f"summary {SECRET}", "at": NOW - age}],
        facts=[{"fact_id": 5, "label": "Interests", "value": SECRET, "at": NOW - age}],
    )


def backfill(monkeypatch, items):
    async def load(db, sid):
        return items

    monkeypatch.setattr(bf, "load_student_items", load)
    return asyncio.run(bf.backfill_student(object(), "s1", dry_run=False))


def by_type(db, kind):
    return [c for c in db.chunks.values() if c["t"] == kind]


def test_a_forgotten_turn_stays_gone_after_backfill(fake, monkeypatch):
    backfill(monkeypatch, history())
    victim = by_type(fake, "turn")[0]["id"]

    assert asyncio.run(store.forget(fake, "s1", victim)) is True
    assert len(by_type(fake, "turn")) == 1

    backfill(monkeypatch, history())

    assert len(by_type(fake, "turn")) == 1 and victim not in fake.chunks
    detail = [json.loads(d) for e, d in fake.events if e == "forgotten"][0]
    assert detail["first_message_id"] == 1 and SECRET not in json.dumps(detail)  # source ids, never text


def test_a_forgotten_fact_and_summary_stay_gone(fake, monkeypatch):
    backfill(monkeypatch, history())
    for kind in ("fact", "summary"):
        assert asyncio.run(store.forget(fake, "s1", by_type(fake, kind)[0]["id"]))

    backfill(monkeypatch, history())

    assert by_type(fake, "fact") == [] and by_type(fake, "summary") == [] and len(by_type(fake, "turn")) == 2


def test_forget_all_is_not_undone_by_backfill(fake, monkeypatch):
    backfill(monkeypatch, history())

    assert asyncio.run(store.forget_all(fake, "s1")) == 4
    counts = backfill(monkeypatch, history())

    assert fake.chunks == {} and counts["turns"] == 2  # counted as seen, but nothing written


def test_new_messages_after_forget_all_are_still_indexed(fake, monkeypatch):
    backfill(monkeypatch, history())
    asyncio.run(store.forget_all(fake, "s1"))
    fresh = history(turn_count=0)
    fresh.turns = [{"conversation_id": "c1", "first_id": 91, "last_id": 92, "question": "new", "reply": "ok", "at": datetime.now(UTC) + timedelta(seconds=5)}]
    fresh.summaries = []
    fresh.facts = []

    backfill(monkeypatch, fresh)

    assert [c["fm"] for c in fake.chunks.values()] == [91]


def test_the_live_write_path_also_skips_forgotten_sources(fake, monkeypatch):
    backfill(monkeypatch, history(turn_count=1))
    for kind in ("turn", "summary", "fact"):
        asyncio.run(store.forget(fake, "s1", by_type(fake, kind)[0]["id"]))

    user, reply = SimpleNamespace(id=1, content="again"), SimpleNamespace(id=2, content="ok")
    asyncio.run(service.index_turn("s1", "c1", user, reply))
    asyncio.run(service.index_summary("s1", "c1", "a summary"))
    asyncio.run(service.index_fact("s1", 5, "Interests", "robots"))

    assert by_type(fake, "turn") == [] and by_type(fake, "summary") == [] and by_type(fake, "fact") == []

    # After forget-all, a turn happening now is indexed again.
    asyncio.run(store.forget_all(fake, "s1"))
    asyncio.run(service.index_turn("s1", "c1", SimpleNamespace(id=7, content="hi"), SimpleNamespace(id=8, content="ok")))
    assert [c["fm"] for c in fake.chunks.values()] == [7]


def test_pending_embeddings_filters_by_student_explicitly():
    db = FakeDB()

    async def execute(stmt, params=None):
        db.statements.append((" ".join(str(stmt).split()), params))
        return Result([])

    db.execute = execute
    asyncio.run(store.pending_embeddings(db, "s1", 5))
    sql, params = db.statements[0]

    assert "student_id = :s" in sql and params["s"] == "s1"


def test_history_and_export_apply_the_retention_rule():
    db = FakeDB()

    async def execute(stmt, params=None):
        db.statements.append((" ".join(str(stmt).split()), params))
        return Result([])

    db.execute = execute
    asyncio.run(store.history(db, "s1"))
    asyncio.run(store.export_memory(db, "s1"))

    for sql, _ in db.statements[:2]:
        assert "retention_days" in sql and "expires_at" in sql and "pinned" in sql


def test_sweep_job_runs_per_student_in_scope_and_reschedules(monkeypatch):
    scopes, swept = [], []

    @asynccontextmanager
    async def scope(factory, sid):
        scopes.append(sid)
        yield object()

    async def sweep(db, sid):
        swept.append(sid)
        return 2

    class Factory:
        def __call__(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, stmt):
            return SimpleNamespace(scalars=lambda: iter(["a", "b"]))

    class Queue:
        def __init__(self):
            self.done, self.scheduled = [], []

        async def claim(self, kinds):
            assert worker.SWEEP_KIND in kinds
            return job_queue.Job(1, worker.SWEEP_KIND, None) if not self.done else None

        async def complete(self, job):
            self.done.append(job.id)

        async def schedule(self, kind, delay):
            self.scheduled.append((kind, delay))

    monkeypatch.setattr(store, "student_scope", scope)
    monkeypatch.setattr(store, "sweep_student", sweep)
    queue = Queue()

    assert asyncio.run(worker.run_once(queue, Factory())) is True
    assert scopes == swept == ["a", "b"]
    assert queue.scheduled == [(worker.SWEEP_KIND, worker.SWEEP_EVERY_SECONDS)]


def test_failed_sweep_that_gives_up_is_rescheduled(monkeypatch):
    """A sweep out of retries must still come back, or retention stops until a restart."""

    async def boom(job, factory, embedder_factory):
        raise RuntimeError("db down")

    class Queue:
        def __init__(self, will_retry):
            self.will_retry, self.scheduled = will_retry, []

        async def claim(self, kinds):
            return job_queue.Job(1, worker.SWEEP_KIND, None)

        async def fail(self, job, error):
            return self.will_retry

        async def schedule(self, kind, delay):
            self.scheduled.append((kind, delay))

    monkeypatch.setattr(worker, "run_job", boom)

    gave_up, retrying = Queue(will_retry=False), Queue(will_retry=True)
    assert asyncio.run(worker.run_once(gave_up, object())) is True
    assert asyncio.run(worker.run_once(retrying, object())) is True
    assert gave_up.scheduled == [(worker.SWEEP_KIND, worker.SWEEP_EVERY_SECONDS)]
    assert retrying.scheduled == []

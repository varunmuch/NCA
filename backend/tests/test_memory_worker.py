"""The embedding worker: per student, in scope, retried with backoff, idempotent, and never in a reply's way."""

import asyncio

import pytest

from app.memory import service, worker
from app.memory.embedding import HashEmbedder
from app.services import job_queue
from app.services.job_queue import Job
from tests.memory_fakes import World, install, message


@pytest.fixture
def world(monkeypatch):
    return install(monkeypatch, World())


class MemoryQueue:
    """In-memory stand-in for JobQueue: same claim / complete / fail, same backoff and give-up rules."""

    def __init__(self, *jobs):
        self.jobs = list(jobs)
        self.state = {j.id: "queued" for j in jobs}
        self.waits: dict[int, int] = {}
        self.errors: dict[int, str] = {}

    async def claim(self, kinds):
        for job in self.jobs:
            if self.state[job.id] == "queued":
                self.state[job.id] = "running"
                job.attempts += 1
                return job

    async def complete(self, job):
        self.state[job.id] = "done"

    async def fail(self, job, error):
        self.errors[job.id] = error
        if job.attempts >= job.max_attempts:
            self.state[job.id] = "failed"
            return False
        self.waits[job.id] = job_queue.backoff_seconds(job.attempts)
        self.state[job.id] = "queued"
        return True


def job(student="s1", id=1, **kw):
    return Job(id=id, kind=worker.KIND, student_id=student, attempts=0, **kw)


def chunk(world, student, content):
    world.chunks.append({"student": student, "type": "turn", "content": content, "embedding": None})


def embedder_factory():
    return HashEmbedder(384)


def test_embeds_pending_chunks_inside_that_students_scope_only(world):
    chunk(world, "s1", "Student: marine biology\nCounselor: ok")
    chunk(world, "s2", "Student: welding\nCounselor: ok")
    chunk(world, "s1", "Student: nursing\nCounselor: ok")
    queue = MemoryQueue(job("s1"))

    assert asyncio.run(worker.run_once(queue, None, embedder_factory)) is True

    assert queue.state[1] == "done"
    assert [c["embedding"] is not None for c in world.chunks] == [True, False, True]  # s2 untouched
    assert set(world.scopes) == {"s1"}
    assert {c[3] for c in world.calls if c[0] == "set_embedding"} == {"hash-v1"}  # the model name is stored


def test_batches_and_is_idempotent(world):
    for i in range(70):
        chunk(world, "s1", f"Student: topic {i}\nCounselor: ok")

    assert asyncio.run(worker.embed_pending(None, "s1", HashEmbedder(384), batch=32)) == 70
    assert asyncio.run(worker.embed_pending(None, "s1", HashEmbedder(384), batch=32)) == 0  # nothing left, nothing redone
    assert sum(1 for c in world.calls if c[0] == "set_embedding") == 70


def test_empty_queue_is_not_busy(world):
    assert asyncio.run(worker.run_once(MemoryQueue(), None, embedder_factory)) is False


def test_failures_retry_with_growing_backoff_then_give_up(world):
    chunk(world, "s1", "Student: hi there\nCounselor: ok")

    class Down:
        model, dim = "hash-v1", 384

        async def embed(self, texts):
            raise ConnectionError("model not loaded: secret text")

    queue = MemoryQueue(job("s1", max_attempts=3))
    waits = []

    for _ in range(5):
        asyncio.run(worker.run_once(queue, None, lambda: Down()))
        waits.append(queue.waits.get(1))

    assert waits[:2] == [5, 10] and queue.state[1] == "failed"
    assert queue.errors[1] == "ConnectionError"  # the class only; the message could hold text
    assert world.chunks[0]["embedding"] is None  # still found by keywords


def test_a_failed_job_succeeds_on_retry_without_duplicates(world):
    chunk(world, "s1", "Student: hi there\nCounselor: ok")
    calls = {"n": 0}

    class Flaky(HashEmbedder):
        async def embed(self, texts):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError()
            return await super().embed(texts)

    queue = MemoryQueue(job("s1"))
    flaky = Flaky(384)

    asyncio.run(worker.run_once(queue, None, lambda: flaky))
    assert queue.state[1] == "queued"
    asyncio.run(worker.run_once(queue, None, lambda: flaky))

    assert queue.state[1] == "done" and world.chunks[0]["embedding"] is not None
    assert sum(1 for c in world.calls if c[0] == "set_embedding") == 1


def test_a_slow_embedder_never_blocks_a_reply(world, monkeypatch):
    """The reply path only inserts the chunk and queues a job; it never calls the embedder."""
    class Hangs:
        model, dim = "hash-v1", 384

        async def embed(self, texts):
            raise AssertionError("the reply path must not embed")

    monkeypatch.setattr(service, "get_embedder", lambda: Hangs())
    asyncio.run(asyncio.wait_for(service.index_turn("s1", "c1", message(1, "hello there"), message(2, "hi", "assistant")), 1))

    assert world.chunks[0]["embedding"] is None and ("enqueue", "s1", "embed_memory") in world.calls


def test_wrong_kind_or_missing_student_is_a_failed_job_not_a_crash(world):
    queue = MemoryQueue(Job(id=1, kind="other", student_id="s1", attempts=0))
    asyncio.run(worker.run_once(queue, None, embedder_factory))
    assert queue.errors[1] == "ValueError"


def test_run_forever_stops_and_survives_a_dead_queue(world):
    class Broken:
        async def claim(self, kinds):
            raise ConnectionError("db down")

    async def go():
        stop = asyncio.Event()
        task = asyncio.create_task(worker.run_forever(Broken(), None, stop, idle_seconds=0.01))
        await asyncio.sleep(0.05)
        assert not task.done()  # an outage pauses the loop, it does not end it
        stop.set()
        await asyncio.wait_for(task, 1)

    asyncio.run(go())


def test_backoff_is_capped():
    assert [job_queue.backoff_seconds(n) for n in (1, 2, 3, 20)] == [5, 10, 20, job_queue.MAX_BACKOFF_SECONDS]

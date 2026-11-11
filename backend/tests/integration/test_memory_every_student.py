"""
Every student gets memory with no setup: a brand-new student's first turns are indexed (through the same service the
counselor uses), embedded by the worker, and retrievable; pause and retention are respected on write AND read.
Needs the migrated pgvector database (see test_memory_store.py). Throwaway students only.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.memory import service, store, worker
from app.memory.embedding import HashEmbedder
from app.services.job_queue import JobQueue
from tests.integration.test_memory_store import APP, OWNER, world
from tests.memory_fakes import message

pytestmark = pytest.mark.skipif(not (APP and OWNER), reason="needs CIE_TEST_APP_URL and CIE_TEST_OWNER_URL (a migrated pgvector database)")

EMB = HashEmbedder(384)


@pytest.fixture(autouse=True)
def memory_on(monkeypatch):
    monkeypatch.setenv("CIE_MEMORY", "1")


def run(coro):
    return asyncio.run(coro)


async def say(app, s, question, answer, pair=0):
    """What the counselor does after saving a reply."""
    ids = s["msgs"][2 * pair: 2 * pair + 2]
    await service.index_turn(s["id"], s["conv"], message(ids[0], question), message(ids[1], answer, "assistant"), factory=app)


async def drain(app):
    queue = JobQueue(app)
    while await worker.run_once(queue, app, lambda: EMB):
        pass


async def remember(app, s, query, floor=None, embedder=EMB):
    return await service.recall(s["id"], s["conv"], query, floor, factory=app, embedder=embedder)


async def count(owner, sql, **params):
    async with owner() as db:
        return (await db.execute(text(sql), params)).scalar_one()


def test_a_brand_new_student_is_indexed_embedded_and_retrievable_with_no_setup():
    async def go():
        async with world("new") as (app, owner, w):
            s = w["new"]
            assert await count(owner, "SELECT count(*) FROM memory_settings WHERE student_id = :s", s=s["id"]) == 0  # no per-user setup

            await say(app, s, "I want to work with sharks and study marine biology", "Marine biology is a great fit for that.", pair=0)
            await say(app, s, "Which colleges have strong oceanography programs", "Here are some to look at.", pair=1)

            assert await count(owner, "SELECT count(*) FROM memory_chunks WHERE student_id = :s", s=s["id"]) == 2
            assert await count(owner, "SELECT count(*) FROM memory_chunks WHERE student_id = :s AND embedding IS NULL", s=s["id"]) == 2
            assert await count(owner, "SELECT count(*) FROM jobs WHERE student_id = :s AND status = 'queued'", s=s["id"]) == 1  # one job, not two

            # Before the worker runs the turns are already found by keywords.
            await drain(app)

            assert await count(owner, "SELECT count(*) FROM memory_chunks WHERE student_id = :s AND embedding IS NULL", s=s["id"]) == 0
            assert await count(owner, "SELECT count(*) FROM jobs WHERE student_id = :s AND status = 'done'", s=s["id"]) == 1

            found = await remember(app, s, "what did I say about sharks?")
            assert "sharks" in found.memory_text and found.memory[0]["id"]
            assert found.memory_text.startswith("<student_memory>")

            # A reply that used it is logged with ids and scores only.
            await service.record_recall(s["id"], s["msgs"][5], found.as_context(), factory=app)
            assert await count(owner, "SELECT count(*) FROM memory_retrievals WHERE student_id = :s AND corpus = 'memory'", s=s["id"]) >= 1

    run(go())


def test_keyword_fallback_finds_turns_before_they_are_embedded():
    class Down:
        model, dim = "hash-v1", 384

        async def embed(self, texts):
            raise ConnectionError("down")

    async def go():
        async with world("kw") as (app, owner, w):
            s = w["kw"]
            await say(app, s, "I love welding and metal fabrication", "Welding pays well.")
            found = await remember(app, s, "welding fabrication", embedder=Down())
            assert "welding" in found.memory_text and found.keyword_only

    run(go())


def test_paused_memory_writes_nothing_and_reads_nothing_then_resumes():
    async def go():
        async with world("p") as (app, owner, w):
            s = w["p"]
            await say(app, s, "I love astronomy and telescopes", "Astronomy is fun.", pair=0)
            await drain(app)
            assert (await remember(app, s, "astronomy telescopes")).memory

            async with store.student_scope(app, s["id"]) as db:
                await store.set_enabled(db, s["id"], False)

            assert (await remember(app, s, "astronomy telescopes")).memory_text == ""  # reads nothing

            await say(app, s, "I also like rocket engines", "Rockets are fun.", pair=1)  # writes nothing
            assert await count(owner, "SELECT count(*) FROM memory_chunks WHERE student_id = :s", s=s["id"]) == 1

            async with store.student_scope(app, s["id"]) as db:
                await store.set_enabled(db, s["id"], True)

            assert (await remember(app, s, "astronomy telescopes")).memory
            await say(app, s, "I also like rocket engines", "Rockets are fun.", pair=1)
            assert await count(owner, "SELECT count(*) FROM memory_chunks WHERE student_id = :s", s=s["id"]) == 2

    run(go())


def test_retention_is_respected_on_read():
    async def go():
        async with world("r") as (app, owner, w):
            s = w["r"]
            old = datetime.now(timezone.utc) - timedelta(days=90)
            async with store.student_scope(app, s["id"]) as db:
                await store.add_turn(db, s["id"], s["conv"], s["msgs"][0], s["msgs"][1], "Student: I love ceramics and pottery\nCounselor: ok", old)
                await store.set_retention(db, s["id"], None)
            await drain_student(app, s)
            assert (await remember(app, s, "ceramics pottery")).memory  # no retention set: still remembered

            async with store.student_scope(app, s["id"]) as db:
                await store.set_retention(db, s["id"], 30)

            assert (await remember(app, s, "ceramics pottery")).memory_text == ""  # older than the window, not retrieved

    run(go())


async def drain_student(app, s):
    await worker.embed_pending(app, s["id"], EMB)


def test_turns_already_in_the_prompt_are_skipped_and_students_are_isolated():
    async def go():
        async with world("a", "b") as (app, owner, w):
            a, b = w["a"], w["b"]
            await say(app, a, "I want to study robotics engineering", "Robotics is exciting.", pair=0)
            await say(app, b, "I want to study robotics too", "Nice.", pair=0)
            await drain(app)

            assert len((await remember(app, a, "robotics engineering")).memory) == 1
            assert (await remember(app, a, "robotics engineering", floor=a["msgs"][0])).memory_text == ""  # already in the prompt

            other = (await remember(app, a, "robotics")).memory_text
            assert "too" not in other  # b's words never reach a

    run(go())

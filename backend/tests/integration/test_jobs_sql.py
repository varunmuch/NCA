"""The jobs SQL: one waiting job per (kind, student), one claim wins, retry with backoff, and a job whose worker died is
claimed again after the lease. Needs the migrated database (see test_memory_store.py). Throwaway students only."""

import asyncio

import pytest
from sqlalchemy import BigInteger, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY

from app.services import job_queue
from app.services.job_queue import JobQueue
from tests.integration.test_memory_store import APP, OWNER, world

pytestmark = pytest.mark.skipif(not (APP and OWNER), reason="needs CIE_TEST_APP_URL and CIE_TEST_OWNER_URL (a migrated pgvector database)")


def test_enqueue_dedupes_claim_complete_fail_and_lease_expiry():
    async def go():
        async with world("a") as (app, owner, w):
            sid = w["a"]["id"]
            queue = JobQueue(app)

            async with app() as db, db.begin():
                assert await job_queue.enqueue(db, "refresh_plan", sid, {"activity_id": 1}) is True
                assert await job_queue.enqueue(db, "refresh_plan", sid, {"activity_id": 2}) is False  # deduped

            job = await queue.claim(["refresh_plan"])
            assert job.student_id == sid and job.payload == {"activity_id": 1} and job.attempts == 1
            assert await queue.claim(["refresh_plan"]) is None  # claimed once only

            assert await queue.fail(job, "RuntimeError") is True  # retried later (backoff)
            assert await queue.claim(["refresh_plan"]) is None

            async with owner() as db, db.begin():
                await db.execute(text("UPDATE jobs SET run_after = now() WHERE id = :i"), {"i": job.id})

            job = await queue.claim(["refresh_plan"])
            assert job.attempts == 2

            # Worker dies: the job stays "running"; after the lease another worker takes it.
            async with owner() as db, db.begin():
                await db.execute(text("UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE id = :i"), {"i": job.id})

            again = await queue.claim(["refresh_plan"])
            assert again.id == job.id and again.attempts == 3

            await queue.touch(again)  # a heartbeat keeps the lease
            assert await queue.claim(["refresh_plan"]) is None

            await queue.complete(again)
            assert await queue.claim(["refresh_plan"]) is None

    asyncio.run(go())


def test_two_workers_never_run_one_students_refresh_at_once_and_a_dropped_retry_cleans_up():
    async def go():
        async with world("a", "b") as (app, owner, w):
            a, b = w["a"]["id"], w["b"]["id"]
            queue = JobQueue(app)

            async with app() as db, db.begin():
                await job_queue.enqueue(db, "refresh_plan", a, {})
                await job_queue.enqueue(db, "refresh_plan", b, {})

            first = await queue.claim(["refresh_plan"])
            assert first.student_id == a

            async with app() as db, db.begin():
                await job_queue.enqueue(db, "refresh_plan", a, {})  # a second one for the same student waits

            second = await queue.claim(["refresh_plan"])  # the other worker takes the other student, not a again
            assert second.student_id == b
            assert await queue.claim(["refresh_plan"]) is None

            await queue.complete(first)
            third = await queue.claim(["refresh_plan"])
            assert third.student_id == a

    asyncio.run(go())


async def _activity(owner, sid, reason):
    async with owner() as db, db.begin():
        return (await db.execute(text(
            "INSERT INTO agent_activity (student_id, kind, status, title, reason, detail, href, created_at) "
            "VALUES (:s, 'refresh_plan', 'running', 't', :r, '', '/plan', now()) RETURNING id"), {"s": sid, "r": reason})).scalar_one()


async def _reasons(owner, ids):
    async with owner() as db:
        rows = (await db.execute(text("SELECT id, reason FROM agent_activity WHERE id = ANY(:i)").bindparams(
            bindparam("i", type_=ARRAY(BigInteger))), {"i": ids})).all()
    return dict(rows)


def test_a_dropped_retry_is_done_its_activity_gone_and_its_reason_folded_into_the_waiting_one():
    async def go():
        async with world("a") as (app, owner, w):
            sid = w["a"]["id"]
            queue = JobQueue(app)
            old, new = await _activity(owner, sid, 'you asked: "swap UCF for USF"'), await _activity(owner, sid, "you logged hours")

            async with app() as db, db.begin():
                await job_queue.enqueue(db, "refresh_plan", sid, {"activity_id": old})

            job = await queue.claim(["refresh_plan"])

            async with app() as db, db.begin():
                assert await job_queue.enqueue(db, "refresh_plan", sid, {"activity_id": new}) is True

            assert await queue.fail(job, "RuntimeError") is False  # dropped, not retried

            async with owner() as db:
                assert (await db.execute(text("SELECT status FROM jobs WHERE id = :i"), {"i": job.id})).scalar_one() == "done"

            left = await _reasons(owner, [old, new])
            assert old not in left
            assert 'you asked: "swap UCF for USF"' in left[new] and "you logged hours" in left[new]

    asyncio.run(go())


def test_no_fold_when_the_combined_reason_would_not_fit_in_255():
    async def go():
        async with world("a") as (app, owner, w):
            sid = w["a"]["id"]
            queue = JobQueue(app)
            old, new = await _activity(owner, sid, "o" * 150), await _activity(owner, sid, "n" * 150)

            async with app() as db, db.begin():
                await job_queue.enqueue(db, "refresh_plan", sid, {"activity_id": old})

            job = await queue.claim(["refresh_plan"])

            async with app() as db, db.begin():
                await job_queue.enqueue(db, "refresh_plan", sid, {"activity_id": new})

            await queue.fail(job, "RuntimeError")
            left = await _reasons(owner, [old, new])
            assert old not in left and left[new] == "n" * 150  # nothing cut mid-sentence, nothing lost from the waiting line

    asyncio.run(go())


def test_schedule_runs_on_real_postgres_and_keeps_one_waiting_job():
    """A real-database check: the unit tests use fakes, and schedule() once failed on
    PostgreSQL with 'inconsistent types deduced for parameter' (text vs varchar)."""
    from sqlalchemy import column, delete, table

    jobs = table("jobs", column("kind"))

    async def go():
        async with world("a") as (app, owner, w):
            queue = JobQueue(app)
            await queue.schedule("test_periodic", 60)
            await queue.schedule("test_periodic", 60)  # already waiting: no second row

            async with owner() as db, db.begin():
                n = (await db.execute(text("SELECT count(*) FROM jobs WHERE kind = 'test_periodic' AND status = 'queued'"))).scalar()
                await db.execute(delete(jobs).where(jobs.c.kind == "test_periodic"))
            assert n == 1

    asyncio.run(go())

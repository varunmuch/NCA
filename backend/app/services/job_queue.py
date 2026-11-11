"""
One durable job queue (the `jobs` table, migration 0007) for every kind of background work.

Why a table: a job survives a restart, retries with backoff, and is claimed by exactly one
worker (FOR UPDATE SKIP LOCKED). A job holds a kind, a student id and a small payload of ids
and counts; never message or document text, so the table is safe to log and inspect.

Enqueue inside the same transaction that creates the work, so the work and its job commit or
roll back together. At most one waiting job per (kind, student): a burst of new chunks makes
one job, and the job loops until nothing is left.
"""

import json
from dataclasses import dataclass, field

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.types import Text

MAX_BACKOFF_SECONDS = 600
STALE_AFTER_SECONDS = 600  # a job "running" this long belongs to a worker that died

_wakers: set = set()


def wake() -> None:
    """Tell in-process workers there is something new to do (they also poll)."""
    for event in list(_wakers):
        event.set()


def register_waker(event) -> None:
    _wakers.add(event)


def unregister_waker(event) -> None:
    _wakers.discard(event)


def backoff_seconds(attempts: int) -> int:
    """5s, 10s, 20s ... capped. `attempts` counts the tries made so far (1 after the first)."""
    return min(5 * 2 ** max(attempts - 1, 0), MAX_BACKOFF_SECONDS)


@dataclass
class Job:
    id: int
    kind: str
    student_id: str | None
    payload: dict = field(default_factory=dict)
    attempts: int = 1
    max_attempts: int = 6


async def enqueue(db: AsyncSession, kind: str, student_id: str | None, payload: dict | None = None) -> None:
    """Queue a job unless one is already waiting for the same kind and student."""
    await db.execute(
        text("""INSERT INTO jobs (kind, student_id, payload) VALUES (:k, :s, CAST(:p AS jsonb))
                ON CONFLICT (kind, student_id) WHERE status = 'queued' DO NOTHING"""),
        {"k": kind, "s": student_id, "p": json.dumps(payload or {})},
    )


class JobQueue:
    """The SQL queue. Tests use an in-memory stand-in with the same three methods."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory

    async def schedule(self, kind: str, delay_seconds: int) -> None:
        """Make sure one job of this student-less kind is waiting or running; if not, queue one to run after the delay.
        For periodic work: the job calls this after it finishes. Two workers racing may queue twice; the work is idempotent."""
        async with self.factory() as db, db.begin():
            await db.execute(
                text("""INSERT INTO jobs (kind, student_id, run_after)
                        SELECT :k, NULL, now() + make_interval(secs => :d)
                        WHERE NOT EXISTS (SELECT 1 FROM jobs WHERE kind = :k AND status IN ('queued', 'running'))"""),
                {"k": kind, "d": delay_seconds},
            )

    async def claim(self, kinds: list[str]) -> Job | None:
        async with self.factory() as db, db.begin():
            row = (await db.execute(
                text("""SELECT id FROM jobs
                        WHERE kind = ANY(:kinds)
                          AND ((status = 'queued' AND run_after <= now())
                               OR (status = 'running' AND locked_at < now() - make_interval(secs => :stale)))
                        ORDER BY run_after, id LIMIT 1 FOR UPDATE SKIP LOCKED""").bindparams(
                    bindparam("kinds", type_=ARRAY(Text))),
                {"kinds": kinds, "stale": STALE_AFTER_SECONDS},
            )).first()

            if row is None:
                return None

            claimed = (await db.execute(
                text("""UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_at = now(), updated_at = now()
                        WHERE id = :id RETURNING id, kind, student_id, payload, attempts, max_attempts"""),
                {"id": row[0]},
            )).one()

        return Job(claimed[0], claimed[1], claimed[2], claimed[3] or {}, claimed[4], claimed[5])

    async def complete(self, job: Job) -> None:
        async with self.factory() as db, db.begin():
            await db.execute(text("UPDATE jobs SET status = 'done', locked_at = NULL, last_error = NULL, updated_at = now() WHERE id = :id"),
                             {"id": job.id})

    async def fail(self, job: Job, error: str) -> bool:
        """Retry later with backoff, or give up after max_attempts. Returns True if it will retry."""
        error = error[:120]

        async with self.factory() as db, db.begin():
            if job.attempts >= job.max_attempts:
                await db.execute(text("UPDATE jobs SET status = 'failed', locked_at = NULL, last_error = :e, updated_at = now() WHERE id = :id"),
                                 {"id": job.id, "e": error})
                return False

            # If a newer job for this student is already waiting, it will do this work too.
            requeued = await db.execute(
                text("""UPDATE jobs SET status = 'queued', locked_at = NULL, last_error = :e, updated_at = now(),
                               run_after = now() + make_interval(secs => :wait)
                        WHERE id = :id
                          AND NOT EXISTS (SELECT 1 FROM jobs o WHERE o.kind = jobs.kind AND o.student_id IS NOT DISTINCT FROM jobs.student_id
                                          AND o.status = 'queued' AND o.id <> jobs.id)"""),
                {"id": job.id, "e": error, "wait": backoff_seconds(job.attempts)},
            )

            if requeued.rowcount == 0:
                await db.execute(text("UPDATE jobs SET status = 'done', locked_at = NULL, last_error = :e, updated_at = now() WHERE id = :id"),
                                 {"id": job.id, "e": error})

        return True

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

from sqlalchemy import bindparam, delete, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.types import Text

from app.db.models import AgentActivity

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


async def enqueue(db: AsyncSession, kind: str, student_id: str | None, payload: dict | None = None) -> bool:
    """Queue a job unless one is already waiting for the same kind and student. True if a new job was queued."""
    result = await db.execute(
        text("""INSERT INTO jobs (kind, student_id, payload) VALUES (:k, :s, CAST(:p AS jsonb))
                ON CONFLICT (kind, student_id) WHERE status = 'queued' DO NOTHING"""),
        {"k": kind, "s": student_id, "p": json.dumps(payload or {})},
    )
    return result.rowcount > 0


class JobQueue:
    """The SQL queue. Tests use an in-memory stand-in with the same three methods."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory

    async def schedule(self, kind: str, delay_seconds: int) -> None:
        """Make sure one job of this student-less kind is waiting or running; if not, queue one to run after the delay.
        For periodic work: the job calls this after it finishes. Two workers racing may queue twice; the work is idempotent."""
        async with self.factory() as db, db.begin():
            await db.execute(
                # One explicit type for :k; PostgreSQL otherwise infers text in one place and varchar in the other.
                text("""INSERT INTO jobs (kind, student_id, run_after)
                        SELECT CAST(:k AS varchar), NULL, now() + make_interval(secs => CAST(:d AS double precision))
                        WHERE NOT EXISTS (SELECT 1 FROM jobs WHERE kind = CAST(:k AS varchar) AND status IN ('queued', 'running'))"""),
                {"k": kind, "d": delay_seconds},
            )

    async def claim(self, kinds: list[str]) -> Job | None:
        async with self.factory() as db, db.begin():
            row = (await db.execute(
                text("""SELECT id FROM jobs
                        WHERE kind = ANY(:kinds)
                          AND ((status = 'queued' AND run_after <= now())
                               OR (status = 'running' AND locked_at < now() - make_interval(secs => :stale)))
                          AND NOT EXISTS (SELECT 1 FROM jobs r WHERE r.kind = jobs.kind AND r.student_id = jobs.student_id
                                          AND r.status = 'running' AND r.id <> jobs.id
                                          AND r.locked_at >= now() - make_interval(secs => :stale))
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

    async def _fold_activity(self, db: AsyncSession, job: Job) -> None:
        """This job was dropped for a newer waiting one: move its reason onto the waiting job's activity line (if it fits)
        and remove its own line, so nothing stays "running" forever and the student's request is not lost."""
        activity = (job.payload or {}).get("activity_id")

        if not activity or not job.student_id:
            return

        await db.execute(
            text("""UPDATE agent_activity w SET reason = w.reason || ' and ' || o.reason
                    FROM agent_activity o, jobs wj
                    WHERE o.id = :act AND wj.kind = :k AND wj.student_id = :s AND wj.status = 'queued'
                      AND w.id = (wj.payload->>'activity_id')::bigint AND w.id <> o.id
                      AND o.reason <> '' AND position(o.reason in w.reason) = 0
                      AND length(w.reason) + 5 + length(o.reason) <= 255"""),
            {"act": activity, "k": job.kind, "s": job.student_id},
        )
        await db.execute(delete(AgentActivity).where(AgentActivity.id == activity))

    async def touch(self, job: Job) -> None:
        """Heartbeat: a job that is still being worked on keeps its lease, so a slow one is not claimed twice."""
        async with self.factory() as db, db.begin():
            await db.execute(text("UPDATE jobs SET locked_at = now() WHERE id = :id AND status = 'running'"), {"id": job.id})

    async def complete(self, job: Job) -> None:
        async with self.factory() as db, db.begin():
            await db.execute(text("UPDATE jobs SET status = 'done', locked_at = NULL, last_error = NULL, updated_at = now() WHERE id = :id"),
                             {"id": job.id})

    async def fail(self, job: Job, error: str) -> bool:
        """Retry later with backoff, or give up after max_attempts. Returns True only if this job will run again; False
        when it gave up or was dropped because a newer job for the same student is already waiting (that one does the work)."""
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
                await self._fold_activity(db, job)
                return False

        return True

"""
The embedding worker: fills in vectors for memory chunks, one student per job.

A chat reply only inserts chunks (embedding NULL) and queues a job; this worker embeds them
later, so an embedder that is slow, down or still loading can never delay or fail a reply.
Chunks are found by keywords until their vector arrives.

Per job: read a batch of one student's pending chunks inside student_scope (row-level
security), embed OUTSIDE any transaction (CPU work in a thread), write the vectors back in a
second student_scope. Idempotent: only chunks with no vector are picked, a retried job
re-embeds what is left, and a chunk forgotten in between is simply skipped.

Failures retry with backoff (job_queue.backoff_seconds) and end as 'failed' after
max_attempts. Logs carry ids, counts and exception class names, never text.

Run inside the app (lifespan) or on its own:  python -m scripts.run_worker [--once]
"""

import asyncio
import logging
import os
from collections.abc import Callable

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.memory import store
from app.memory.embedding import Embedder, get_embedder
from app.services import agent, job_queue, rate_limit

log = logging.getLogger(__name__)

KIND = "embed_memory"
SWEEP_KIND = "sweep_memory"      # retention: delete chunks past each student's window (periodic, no student on the job)
SWEEP_EVERY_SECONDS = 24 * 3600
BATCH = 32
MAX_BATCHES_PER_JOB = 50  # a job that has this much to do re-queues itself rather than hogging the worker
IDLE_POLL_SECONDS = 5.0


async def embed_pending(factory, student_id: str, embedder: Embedder, *, batch: int = BATCH, max_batches: int = MAX_BATCHES_PER_JOB) -> int:
    """Embed this student's pending chunks. Returns how many got a vector."""
    done = 0

    for _ in range(max_batches):
        async with store.student_scope(factory, student_id) as db:
            pending = await store.pending_embeddings(db, student_id, batch)

        if not pending:
            break

        vectors = await embedder.embed([content for _, content in pending])

        if len(vectors) != len(pending):
            raise RuntimeError("embedder returned a different number of vectors")

        async with store.student_scope(factory, student_id) as db:
            for (chunk_id, _), vector in zip(pending, vectors, strict=True):
                await store.set_embedding(db, student_id, chunk_id, vector, embedder.model)

        done += len(pending)

        if len(pending) < batch:
            break

    return done


async def sweep_all(factory) -> int:
    """Retention sweep as the app role: one student per transaction inside student_scope, so row-level security
    still applies (sweep_expired_memory() is owner-only and is not needed here). Returns chunks removed."""
    async with factory() as db:
        student_ids = list((await db.execute(text("SELECT id FROM students ORDER BY id"))).scalars())

    removed = 0

    for student_id in student_ids:
        async with store.student_scope(factory, student_id) as db:
            removed += await store.sweep_student(db, student_id)

    return removed


MEMORY_KINDS = [KIND, SWEEP_KIND]
HEARTBEAT_SECONDS = 60


async def _heartbeat(queue, job: job_queue.Job) -> None:
    """Keep the job's lease fresh while it runs, so only a worker that died loses it."""
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)

        try:
            await queue.touch(job)
        except asyncio.CancelledError:
            raise
        except (OSError, SQLAlchemyError) as exc:  # a missed beat must not kill the job
            log.warning("job heartbeat failed: job=%s error=%s", job.id, type(exc).__name__)


async def run_job(job: job_queue.Job, factory, embedder_factory: Callable[[], Embedder] = get_embedder) -> int:
    if job.kind in agent.KINDS:  # plan and major refreshes share this queue
        await agent.run_job(job)
        return 0

    if job.kind == SWEEP_KIND:
        removed = await sweep_all(factory)

        try:  # old rate-limit counters go with the daily sweep; their failure must not fail memory retention
            await rate_limit.sweep_old(factory)
        except Exception as exc:
            log.warning("rate-limit counter sweep failed: error=%s", type(exc).__name__)

        return removed

    if job.kind != KIND or not job.student_id:
        raise ValueError(f"unknown job kind {job.kind}")
    count = await embed_pending(factory, job.student_id, embedder_factory())

    if count >= BATCH * MAX_BATCHES_PER_JOB:
        # A very large backlog: queue a follow-up job instead of holding the worker.
        async with store.student_scope(factory, job.student_id) as db:
            await job_queue.enqueue(db, KIND, job.student_id)

    return count


async def run_once(queue, factory, embedder_factory: Callable[[], Embedder] = get_embedder, kinds: list[str] | None = None) -> bool:
    """Claim and run one job. Returns False when there was nothing to do. Never raises."""
    job = await queue.claim(kinds or MEMORY_KINDS)

    if job is None:
        return False

    beat = asyncio.create_task(_heartbeat(queue, job)) if hasattr(queue, "touch") else None

    try:
        count = await run_job(job, factory, embedder_factory)
        await queue.complete(job)

        if job.kind == SWEEP_KIND:
            await queue.schedule(SWEEP_KIND, SWEEP_EVERY_SECONDS)

        log.info("memory embed job done: job=%s embedded=%d", job.id, count)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # the message may hold text (SQL parameters), so log the class only
        will_retry = await queue.fail(job, type(exc).__name__)
        log.warning("memory embed job failed: job=%s attempt=%d error=%s retry=%s", job.id, job.attempts, type(exc).__name__, will_retry)

        if job.kind == SWEEP_KIND and not will_retry:
            # A sweep that gave up must still come back tomorrow, or retention stops until a restart.
            try:
                await queue.schedule(SWEEP_KIND, SWEEP_EVERY_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as again:
                log.warning("memory sweep reschedule failed: error=%s", type(again).__name__)
    finally:
        if beat is not None:
            beat.cancel()

    return True


async def run_forever(queue, factory, stop: asyncio.Event | None = None, *, idle_seconds: float = IDLE_POLL_SECONDS,
                      embedder_factory: Callable[[], Embedder] = get_embedder, kinds: list[str] | None = None) -> None:
    """Poll the queue until stopped. A DB outage pauses the loop; it does not end it. `kinds` defaults to memory jobs."""
    wake = asyncio.Event()
    job_queue.register_waker(wake)

    if kinds is None:
        try:  # make sure the daily retention sweep exists (a first one runs shortly after start)
            await queue.schedule(SWEEP_KIND, 60)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("memory sweep could not be scheduled: error=%s", type(exc).__name__)

    try:
        while stop is None or not stop.is_set():
            try:
                busy = await run_once(queue, factory, embedder_factory, kinds)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("memory worker could not reach the queue: error=%s", type(exc).__name__)
                busy = False

            if busy:
                continue

            wake.clear()

            try:
                await asyncio.wait_for(wake.wait(), timeout=idle_seconds)
            except asyncio.TimeoutError:
                pass
    finally:
        job_queue.unregister_waker(wake)


def start(factory, *, memory: bool = True, agent_workers: int | None = None) -> asyncio.Task:
    """Start the workers as one background task of the running app (lifespan): one loop for memory jobs (if memory is
    on) and CIE_AGENT_WORKERS loops (default 2) for plan and major refreshes, so a slow plan never delays embedding."""
    try:
        count = agent_workers if agent_workers is not None else int(os.getenv("CIE_AGENT_WORKERS", "2"))
    except ValueError:
        count = 2

    queue = job_queue.JobQueue(factory)
    loops = [run_forever(queue, factory, kinds=agent.KINDS) for _ in range(max(1, count))]

    if memory:
        loops.append(run_forever(queue, factory))

    async def all_loops() -> None:
        await asyncio.gather(*loops)

    return asyncio.create_task(all_loops(), name="job-workers")

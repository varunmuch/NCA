"""Plan and major refreshes ride the durable jobs table: they enqueue (no create_task, no in-memory map), keep the
activity line the frontend polls, hold ids only in the payload, and retry on failure (no database; SQL in integration)."""

import asyncio
import inspect
import re
from pathlib import Path

import pytest

from app.memory import worker
from app.services import agent, job_queue
from app.services.job_queue import Job


class Row:
    pass


class FakeSession:
    def __init__(self, store):
        self.store = store

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def begin(self):
        return self

    def add(self, row):
        self.pending = row

    async def flush(self):
        self.pending.id = len(self.store["activities"]) + 1
        self.store["activities"][self.pending.id] = self.pending

    async def delete(self, row):
        self.store["activities"].pop(row.id, None)

    async def get(self, model, id):
        return self.store["activities"].get(id)

    async def execute(self, *a, **k):
        waiting = self.store["waiting"]

        class Result:
            def scalar(self_inner):
                return waiting

        return Result()

    async def commit(self):
        pass


@pytest.fixture
def store(monkeypatch):
    data = {"activities": {}, "jobs": [], "waiting": None, "plan": True}
    monkeypatch.setattr(agent, "AsyncSessionLocal", lambda: FakeSession(data))

    async def enqueue(db, kind, student_id, payload=None):
        if any(j[0] == kind and j[1] == student_id for j in data["jobs"]):
            return False
        data["jobs"].append((kind, student_id, payload))
        data["waiting"] = payload["activity_id"]
        return True

    async def has_plan(student_id):
        return data["plan"]

    monkeypatch.setattr(job_queue, "enqueue", enqueue)
    monkeypatch.setattr(agent, "_has_plan", has_plan)
    return data


def test_agent_py_has_no_in_memory_job_map_or_create_task():
    source = Path(inspect.getfile(agent)).read_text()
    assert not re.search(r"^_running\s*:\s*dict", source, re.MULTILINE)
    assert "create_task" not in source


def test_a_plan_refresh_enqueues_a_job_with_ids_only(store, monkeypatch):
    def no_task(*a, **k):
        raise AssertionError("must not start an in-process task")

    monkeypatch.setattr(asyncio, "create_task", no_task)

    outcome = asyncio.run(agent.queue("s1", "refresh_plan", 'you asked: "swap UCF for USF"'))

    assert outcome == "started"
    [(kind, student, payload)] = store["jobs"]
    assert (kind, student) == ("refresh_plan", "s1")
    assert set(payload) == {"activity_id"}  # an id, never the reason or any message text
    activity = store["activities"][payload["activity_id"]]
    assert activity.status == "running" and activity.student_id == "s1"  # what the frontend polls
    assert "USF" in activity.reason  # the words stay in the student's own activity row


def test_a_second_trigger_is_folded_into_the_waiting_job(store):
    assert asyncio.run(agent.queue("s1", "refresh_plan", "you uploaded a transcript")) == "started"
    assert asyncio.run(agent.queue("s1", "refresh_plan", "you logged service hours")) == "merged"

    assert len(store["jobs"]) == 1 and len(store["activities"]) == 1  # one job, one line
    [activity] = store["activities"].values()
    assert "transcript" in activity.reason and "service hours" in activity.reason


def test_different_students_and_kinds_each_get_a_job(store):
    asyncio.run(agent.queue("s1", "refresh_plan", "a"))
    asyncio.run(agent.queue("s2", "refresh_plan", "b"))
    asyncio.run(agent.queue("s1", "refresh_majors", "c"))
    assert len(store["jobs"]) == 3


def test_a_failed_job_raises_for_retry_and_only_the_last_try_shows_failed(store, monkeypatch):
    asyncio.run(agent.queue("s1", "refresh_plan", "x"))
    activity_id = store["jobs"][0][2]["activity_id"]

    async def boom(student_id, reason, activity):
        raise RuntimeError("model down")

    monkeypatch.setattr(agent, "_refresh_plan", boom)
    finished = []

    async def finish(activity, **kw):
        finished.append(kw["status"])

    monkeypatch.setattr(agent, "_finish", finish)

    job = Job(id=1, kind="refresh_plan", student_id="s1", payload={"activity_id": activity_id}, attempts=1, max_attempts=3)

    with pytest.raises(RuntimeError):
        asyncio.run(agent.run_job(job))

    assert finished == []  # will retry: still "running" for the student

    job.attempts = 3

    with pytest.raises(RuntimeError):
        asyncio.run(agent.run_job(job))

    assert finished == ["failed"]


def test_the_majors_job_queues_the_plan_refresh_when_it_finishes(store, monkeypatch):
    asyncio.run(agent.queue("s1", "refresh_majors", "you took the quiz"))
    activity_id = store["jobs"][0][2]["activity_id"]

    async def majors(student_id, reason, activity):
        return True

    monkeypatch.setattr(agent, "_refresh_majors", majors)
    asyncio.run(agent.run_job(Job(id=1, kind="refresh_majors", student_id="s1", payload={"activity_id": activity_id})))

    assert [j[0] for j in store["jobs"]] == ["refresh_majors", "refresh_plan"]


class LeaseQueue:
    """claim / fail with the same lease and retry rules as the SQL queue, on a fake clock."""

    def __init__(self, job):
        self.job, self.state, self.locked_at, self.now = job, "queued", None, 0
        self.run_after = 0

    async def claim(self, kinds):
        due = self.state == "queued" and self.run_after <= self.now
        stale = self.state == "running" and self.now - self.locked_at > job_queue.STALE_AFTER_SECONDS

        if self.job.kind in kinds and (due or stale):
            self.state, self.locked_at = "running", self.now
            self.job.attempts += 1
            return self.job

    async def touch(self, job):
        self.locked_at = self.now

    async def complete(self, job):
        self.state = "done"

    async def fail(self, job, error):
        if job.attempts >= job.max_attempts:
            self.state = "failed"
            return False
        self.state, self.run_after = "queued", self.now + job_queue.backoff_seconds(job.attempts)
        return True


def test_worker_runs_agent_jobs_retries_failures_and_reclaims_after_the_lease(monkeypatch):
    calls = []

    async def run_job(job):
        calls.append(job.attempts)

        if len(calls) == 1:
            raise RuntimeError("down")

    monkeypatch.setattr(agent, "run_job", run_job)
    queue = LeaseQueue(Job(id=1, kind="refresh_plan", student_id="s1", payload={"activity_id": 1}, attempts=0))

    assert asyncio.run(worker.run_once(queue, None, kinds=agent.KINDS)) is True  # fails, goes back to queued
    assert queue.state == "queued" and asyncio.run(worker.run_once(queue, None, kinds=agent.KINDS)) is False  # backing off

    queue.now = 10
    assert asyncio.run(worker.run_once(queue, None, kinds=agent.KINDS)) is True
    assert queue.state == "done" and calls == [1, 2]

    # A worker that died mid-job: running, never completed. Before the lease ends nobody else takes it ...
    dead = LeaseQueue(Job(id=2, kind="refresh_plan", student_id="s1", payload={"activity_id": 1}, attempts=0))
    asyncio.run(dead.claim(agent.KINDS))
    dead.now = job_queue.STALE_AFTER_SECONDS - 1
    assert asyncio.run(dead.claim(agent.KINDS)) is None
    # ... after it, the job is retried.
    dead.now = job_queue.STALE_AFTER_SECONDS + 1
    assert asyncio.run(worker.run_once(dead, None, kinds=agent.KINDS)) is True and dead.state == "done"


def test_memory_worker_does_not_claim_agent_jobs_by_default():
    assert not set(agent.KINDS) & set(worker.MEMORY_KINDS)


# --- reviewer fixes: reason clipping, enqueue race, claim and fail SQL shape ---


def test_a_long_request_is_cut_inside_its_quotes_and_still_parses():
    long = 'you asked: "' + "swap UCF for USF " * 40 + '"'
    clipped = agent.clip_reason(long)

    assert len(clipped) <= agent.REASON_MAX and clipped.endswith('"')
    [request] = agent.student_requests(clipped)
    assert request.startswith("swap UCF for USF")


def test_merged_requests_are_all_kept_and_other_reasons_ignored():
    merged = 'you asked: "swap UCF for USF" and you logged hours and you asked: "add a CS class"'
    assert agent.student_requests(merged) == ["swap UCF for USF", "add a CS class"]
    assert agent.student_requests("you uploaded a transcript") == []


def test_a_merge_that_does_not_fit_is_clipped_not_dropped_mid_quote(store):
    asyncio.run(agent.queue("s1", "refresh_plan", "x" * 200))
    asyncio.run(agent.queue("s1", "refresh_plan", 'you asked: "' + "y" * 100 + '"'))
    [activity] = store["activities"].values()

    assert len(activity.reason) <= agent.REASON_MAX and activity.reason.endswith('"')


def test_enqueue_is_retried_once_when_the_waiting_job_was_claimed_meanwhile(store, monkeypatch):
    calls = []

    async def enqueue(db, kind, student_id, payload=None):
        calls.append(payload["activity_id"])
        return len(calls) > 1  # first insert hits a job that is claimed before we can look at it

    monkeypatch.setattr(job_queue, "enqueue", enqueue)
    store["waiting"] = None

    assert asyncio.run(agent.queue("s1", "refresh_plan", "you asked: \"swap\"")) == "started"
    assert len(calls) == 2 and len(store["activities"]) == 1  # the first line was removed, the second one stays


def test_when_the_race_happens_twice_nothing_is_reported_as_merged(store, monkeypatch, caplog):
    async def enqueue(db, kind, student_id, payload=None):
        return False

    monkeypatch.setattr(job_queue, "enqueue", enqueue)
    store["waiting"] = None

    assert asyncio.run(agent.queue("s1", "refresh_plan", "you asked: \"secret words\"")) == "not_queued"
    assert "secret words" not in caplog.text and not store["activities"]


def test_load_chat_has_no_live_override():
    source = (Path(__file__).parent.parent / "scripts" / "load_chat.py").read_text()
    assert "allow-live" not in source and "allow_live" not in source


def test_rate_limit_check_no_longer_deletes_in_the_request():
    from app.services import rate_limit

    assert "DELETE" not in inspect.getsource(rate_limit._count)
    assert "rate_limit.sweep_old" in inspect.getsource(worker.run_job)


def test_plan_routes_answer_busy_with_the_chat_message_and_503():
    from app.api import student_routes
    from app.core.llm import BUSY_MESSAGE, LLMBusy, LLMError

    busy = student_routes._plan_error(LLMBusy(BUSY_MESSAGE))
    assert busy.status_code == 503 and busy.detail == BUSY_MESSAGE
    other = student_routes._plan_error(LLMError("x"))
    assert other.status_code == 503 and other.detail != BUSY_MESSAGE

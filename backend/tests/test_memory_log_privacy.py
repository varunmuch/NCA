"""No message, summary, fact or document text reaches logs or retrieval records, even when things fail."""

import asyncio
import json
import logging

import pytest

from app.memory import service, worker
from app.memory.embedding import HashEmbedder
from tests.memory_fakes import World, hit, install, message
from tests.test_memory_worker import MemoryQueue, chunk, job

SECRET = "my-secret-sentence-about-gertrude-and-her-diagnosis"


@pytest.fixture
def world(monkeypatch):
    return install(monkeypatch, World())


def boom(*a, **k):
    # What a driver error looks like: the message carries the SQL parameters, which carry the text.
    return RuntimeError(f"INSERT ... parameters: ('{SECRET}',)")


def test_logs_stay_clean_when_every_memory_step_fails(world, caplog):
    for name in ("add_turn", "add_summary", "upsert_fact", "retire_fact", "search", "record_retrieval"):
        world.fail[name] = boom()

    with caplog.at_level(logging.DEBUG):
        asyncio.run(service.index_turn("s1", "c1", message(1, SECRET), message(2, SECRET, "assistant")))
        asyncio.run(service.index_summary("s1", "c1", SECRET))
        asyncio.run(service.index_fact("s1", 1, "Interests", SECRET))
        asyncio.run(service.retire_fact("s1", 1))
        asyncio.run(service.recall("s1", "c1", SECRET, 5, embedder=HashEmbedder(384)))
        asyncio.run(service.record_recall("s1", 9, {"memory_recall": {"memory": [{"id": 1, "score": 0.1}], "knowledge": []}}))

    assert caplog.records, "failures should be logged (counts and class names)"
    assert SECRET not in caplog.text and "gertrude" not in caplog.text.lower()
    assert "RuntimeError" in caplog.text


def test_worker_logs_and_job_errors_hold_no_text(world, caplog):
    chunk(world, "s1", f"Student: {SECRET}\nCounselor: ok")

    class Down:
        model, dim = "hash-v1", 384

        async def embed(self, texts):
            raise ConnectionError(f"failed for {texts}")

    queue = MemoryQueue(job("s1"))

    with caplog.at_level(logging.DEBUG):
        asyncio.run(worker.run_once(queue, None, lambda: Down()))
        asyncio.run(worker.run_once(queue, None, lambda: HashEmbedder(384)))

    assert SECRET not in caplog.text
    assert SECRET not in json.dumps(queue.errors)


def test_a_normal_turn_logs_nothing_with_text(world, caplog):
    world.search_result = [hit(1, f"Student: {SECRET}\nCounselor: ok")]

    with caplog.at_level(logging.DEBUG):
        context = asyncio.run(service.recall("s1", "c1", "tell me about gertrude", 5, embedder=HashEmbedder(384))).as_context()
        asyncio.run(service.record_recall("s1", 9, context))
        asyncio.run(service.index_turn("s1", "c1", message(1, SECRET), message(2, "reply", "assistant")))

    assert SECRET not in caplog.text and "gertrude" not in caplog.text.lower()


def test_retrieval_records_are_ids_ranks_and_scores(world):
    world.search_result = [hit(1, f"Student: {SECRET}\nCounselor: ok", score=0.4)]
    world.knowledge_result = [{"id": 3, "title": SECRET, "content": SECRET, "source": "BLS", "as_of": None, "score": 0.1}]
    context = asyncio.run(service.recall("s1", "c1", "tell me more please", 5, embedder=HashEmbedder(384))).as_context()
    asyncio.run(service.record_recall("s1", 9, context))

    written = [c for c in world.calls if c[0] == "record_retrieval"]
    assert written and SECRET not in json.dumps(written)
    for call in written:
        assert all(set(item) == {"id", "score"} for item in call[4])
    # the only text in the context is the prompt block, never the record
    assert SECRET not in json.dumps(context["memory_recall"])

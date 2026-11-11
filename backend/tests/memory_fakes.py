"""
Fakes for memory tests that run without a database or a model: a student_scope that records
which student it was opened for, and a store whose calls insist the scope is open.
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

from app.memory import service, store
from app.services import job_queue


class World:
    """Records what happened, in order, and which student's scope each call ran in."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.active: str | None = None
        self.scopes: list[str] = []
        self.paused: set[str] = set()
        self.retention: dict[str, int] = {}
        self.chunks: list[dict] = []
        self.search_args: list[dict] = []
        self.search_result: list = []
        self.knowledge_result: list = []
        self.fail: dict[str, Exception] = {}

    def record(self, name, student_id, *info):
        assert self.active == student_id, f"{name} ran outside student_scope for {student_id}"
        if name in self.fail:
            raise self.fail[name]
        self.calls.append((name, student_id, *info))


def install(monkeypatch, world: World) -> World:
    DB = object()

    @asynccontextmanager
    async def scope(factory, student_id):
        world.active = student_id
        world.scopes.append(student_id)
        try:
            yield DB
        finally:
            world.active = None

    async def add_turn(db, sid, conv, first, last, content, at, **kw):
        world.record("add_turn", sid, conv, first, last)
        if sid in world.paused:
            return None
        world.chunks.append({"student": sid, "type": "turn", "content": content, "embedding": None})
        return len(world.chunks)

    async def add_summary(db, sid, conv, content, at, **kw):
        world.record("add_summary", sid, conv)
        return 100

    async def upsert_fact(db, sid, fact_id, content, at):
        world.record("upsert_fact", sid, fact_id)
        return 200

    async def retire_fact(db, sid, fact_id):
        world.record("retire_fact", sid, fact_id)
        return 1

    async def search(db, sid, vector, query, model, **kw):
        world.record("search", sid, model)
        world.search_args.append({"vector": vector, "query": query, "model": model, **kw})
        return [] if sid in world.paused else list(world.search_result)

    async def search_knowledge(db, vector, query, model, **kw):
        world.calls.append(("search_knowledge", world.active, model))
        return list(world.knowledge_result)

    async def record_retrieval(db, sid, message_id, corpus, hits, used_ids=()):
        world.record("record_retrieval", sid, message_id, corpus, [dict(h) for h in hits], list(used_ids))

    async def enqueue(db, kind, sid, payload=None):
        world.record("enqueue", sid, kind)

    async def retention_days(db, sid):
        return world.retention.get(sid)

    async def pending(db, sid, limit=32):
        assert sid == world.active
        rows = [(i, c["content"]) for i, c in enumerate(world.chunks, 1) if c["student"] == sid and c["embedding"] is None]
        world.calls.append(("pending", sid, len(rows)))
        return rows[:limit]

    async def set_embedding(db, sid, chunk_id, vector, model):
        world.record("set_embedding", sid, chunk_id, model)
        world.chunks[chunk_id - 1]["embedding"] = list(vector)

    monkeypatch.setattr(store, "student_scope", scope)  # service and worker call store.student_scope
    monkeypatch.setattr(store, "add_turn", add_turn)
    monkeypatch.setattr(store, "add_summary", add_summary)
    monkeypatch.setattr(store, "upsert_fact", upsert_fact)
    monkeypatch.setattr(store, "retire_fact", retire_fact)
    monkeypatch.setattr(store, "search", search)
    monkeypatch.setattr(store, "search_knowledge", search_knowledge)
    monkeypatch.setattr(store, "record_retrieval", record_retrieval)
    monkeypatch.setattr(store, "pending_embeddings", pending)
    monkeypatch.setattr(store, "set_embedding", set_embedding)
    monkeypatch.setattr(job_queue, "enqueue", enqueue)
    monkeypatch.setattr(service, "_retention_days", retention_days)
    monkeypatch.setenv("CIE_MEMORY", "1")
    return world


def message(id, content, role="user"):
    return SimpleNamespace(id=id, content=content, role=role)


def hit(id, content, *, source_type="turn", conversation_id="c1", score=0.5, at=None):
    return store.Hit(id=id, source_type=source_type, conversation_id=conversation_id, first_message_id=id, last_message_id=id,
                     content=content, occurred_at=at or datetime(2026, 10, 1, tzinfo=timezone.utc), similarity=0.5, vec_rank=1,
                     txt_rank=1, score=score)

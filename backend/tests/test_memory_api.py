"""Memory API: the student sees, forgets, pauses and exports only their own memory; no staff route carries it."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from app.api import staff_routes, student_routes
from app.core.security import current_student_id
from app.memory import store
from app.services import memory_manage


def run(coro):
    return asyncio.run(coro)


AT = datetime(2026, 10, 1, tzinfo=UTC)


class FakeMemory:
    """Stands in for the store: every call filters by student id, like the SQL does."""

    def __init__(self):
        self.chunks = [
            {"id": 1, "student_id": "s1", "source_type": "turn", "status": "active", "content": "mine", "occurred_at": AT, "conversation_id": "c1"},
            {"id": 2, "student_id": "s1", "source_type": "fact", "status": "superseded", "content": "old", "occurred_at": AT, "superseded_by": 4},
            {"id": 3, "student_id": "s2", "source_type": "turn", "status": "active", "content": "theirs", "occurred_at": AT, "conversation_id": "c2"},
        ]
        self.enabled = {"s1": True, "s2": True}
        self.scopes = []

    def install(self, monkeypatch):
        @asynccontextmanager
        async def scope(factory, student_id):
            self.scopes.append(student_id)
            yield object()

        async def history(db, sid, limit=50, before=None, include_superseded=True, before_id=None):
            rows = [c for c in self.chunks if c["student_id"] == sid and (include_superseded or c["status"] == "active")]
            return rows[:limit]

        async def forget(db, sid, chunk_id):
            before = len(self.chunks)
            self.chunks = [c for c in self.chunks if not (c["id"] == chunk_id and c["student_id"] == sid)]
            return len(self.chunks) < before

        async def forget_all(db, sid):
            before = len(self.chunks)
            self.chunks = [c for c in self.chunks if c["student_id"] != sid]
            return before - len(self.chunks)

        async def memory_enabled(db, sid):
            return self.enabled[sid]

        async def set_enabled(db, sid, value):
            self.enabled[sid] = value

        async def export_memory(db, sid):
            return [dict(c) for c in self.chunks if c["student_id"] == sid]

        for name, fn in {"student_scope": scope, "history": history, "forget": forget, "forget_all": forget_all, "memory_enabled": memory_enabled,
                             "set_enabled": set_enabled, "export_memory": export_memory}.items():
            monkeypatch.setattr(store, name, fn)
        return self


@pytest.fixture
def mem(monkeypatch):
    return FakeMemory().install(monkeypatch)


def test_history_lists_own_chunks_including_superseded_versions(mem):
    out = run(memory_manage.list_memory("s1"))

    assert [i["id"] for i in out["items"]] == [1, 2]
    assert out["items"][1]["status"] == "superseded" and out["items"][1]["replaced_by"] == 4
    assert out["enabled"] is True and out["next_before"] is None
    assert set(mem.scopes) == {"s1"}


def test_history_can_hide_older_versions(mem):
    assert [i["id"] for i in run(memory_manage.list_memory("s1", include_superseded=False))["items"]] == [1]


def test_one_student_cannot_forget_anothers_chunk(mem):
    with pytest.raises(HTTPException) as err:
        run(memory_manage.forget_one("s1", 3))

    assert err.value.status_code == 404
    assert any(c["id"] == 3 for c in mem.chunks)  # still there


def test_forget_one_removes_only_that_chunk(mem):
    assert run(memory_manage.forget_one("s1", 1)) == {"status": "forgotten"}
    assert [c["id"] for c in mem.chunks] == [2, 3]


def test_forget_all_only_touches_this_student(mem):
    assert run(memory_manage.forget_everything("s1"))["count"] == 2
    assert [c["student_id"] for c in mem.chunks] == ["s2"]


def test_pause_and_resume_change_only_this_student(mem):
    assert run(memory_manage.set_paused("s1", True)) == {"enabled": False}
    assert mem.enabled == {"s1": False, "s2": True}
    assert run(memory_manage.list_memory("s1"))["enabled"] is False
    assert run(memory_manage.set_paused("s1", False)) == {"enabled": True}


def test_export_has_only_own_memories(mem):
    out = run(memory_manage.export_all("s1"))

    assert out["count"] == 2 and {m["student_id"] for m in out["memories"]} == {"s1"}


def test_the_routes_take_the_student_from_the_session_only():
    routes = [r for r in student_routes.router.routes if "/me/memory" in r.path]
    assert len(routes) == 8

    for route in routes:
        assert current_student_id in [d.call for d in route.dependant.dependencies], route.path
        # Only the sharing choice has a body, and it carries no student id.
        assert [p.name for p in route.dependant.body_params] == (["payload"] if route.path.endswith("/sharing") else []), route.path


def test_the_route_handler_passes_the_authenticated_student(mem):
    out = run(student_routes.forget_memory(1, student_id="s1"))

    assert out == {"status": "forgotten"}


def test_no_staff_route_serves_memory():
    paths = [r.path for r in staff_routes.router.routes]

    assert not [p for p in paths if "memory" in p or "message" in p]

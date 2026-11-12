import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import staff_routes, student_routes
from app.services import roadmap_service, update_queue as uq


class FakeDB:
    """Just enough of a session: rows keyed by id, and SQL recognised by its first words."""

    rows: dict = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def commit(self):
        pass

    async def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        rows = FakeDB.rows

        if sql.startswith("SELECT id FROM update_proposals WHERE status = 'pending'"):
            hit = [r for r in rows.values() if r["status"] == "pending" and r["data_file"] == params["f"] and r["target_id"] == params["t"] and r["change"] == params["c"]]
            return SimpleNamespace(first=lambda: (hit[0]["id"],) if hit else None)

        if sql.startswith("INSERT"):
            i = len(rows) + 1
            rows[i] = {"id": i, "source": params["s"], "data_file": params["f"], "target_id": params["t"], "change": params["c"], "entry": __import__("json").loads(params["e"]), "evidence": {}, "status": "pending", "created_at": datetime.now(timezone.utc), "reviewed_at": None}
            return SimpleNamespace(first=lambda: (i,))

        if "WHERE id = :i FOR UPDATE" in sql:
            row = rows.get(params["i"])
            return SimpleNamespace(first=lambda: SimpleNamespace(_mapping=dict(row)) if row else None)

        if sql.startswith("UPDATE"):
            rows[params["i"]].update(status=params["s"], reviewed_at=datetime.now(timezone.utc))
            return None

        if "status = 'pending'" in sql:
            return SimpleNamespace(all=lambda: [SimpleNamespace(_mapping=dict(r)) for r in rows.values() if r["status"] == "pending"])

        if "status = 'approved'" in sql:
            return SimpleNamespace(all=lambda: [SimpleNamespace(_mapping=dict(r)) for r in rows.values() if r["status"] == "approved"])

        raise AssertionError(sql)


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeDB.rows = {}
    monkeypatch.setattr(uq, "AsyncSessionLocal", FakeDB)


def propose(target="a", change="broken", entry=None):
    return asyncio.run(uq.propose("resource_checker", roadmap_service.RESOURCES_FILE, target, change, entry))


def test_proposals_wait_as_pending_and_duplicates_are_skipped():
    assert propose() == 1 and propose() is None
    assert [p["status"] for p in asyncio.run(uq.pending())] == ["pending"]


def test_pending_never_reaches_students_but_approval_does():
    pid = propose()
    assert asyncio.run(uq.approved_since(None)) == []
    asyncio.run(uq.review(pid, "staff1", True))
    assert [u["target_id"] for u in asyncio.run(uq.approved_since(None))] == ["a"]
    assert asyncio.run(uq.pending()) == []


def test_rejected_never_publishes():
    pid = propose()
    asyncio.run(uq.review(pid, "staff1", False))
    assert asyncio.run(uq.approved_since(None)) == []


def test_unsourced_additions_cannot_be_proposed_or_approved():
    with pytest.raises(ValueError):
        propose("d", "add", {"title": "x", "url": "https://x.org"})
    FakeDB.rows[9] = {"id": 9, "source": "s", "data_file": "f", "target_id": "d", "change": "add", "entry": {"title": "x"}, "evidence": {}, "status": "pending", "created_at": None, "reviewed_at": None}
    with pytest.raises(HTTPException) as err:
        asyncio.run(uq.review(9, "staff1", True))
    assert err.value.status_code == 422 and FakeDB.rows[9]["status"] == "pending"


def test_double_review_and_missing_are_refused():
    pid = propose()
    asyncio.run(uq.review(pid, "s", True))
    for bad, code in ((pid, 409), (99, 404)):
        with pytest.raises(HTTPException) as err:
            asyncio.run(uq.review(bad, "s", True))
        assert err.value.status_code == code


def test_review_routes_are_staff_only_and_student_code_never_reads_pending():
    paths = {r.path: r for r in staff_routes.router.routes}
    for tail in ("/updates", "/updates/{proposal_id}/approve", "/updates/{proposal_id}/reject"):
        route = paths["/api/v1/staff" + tail]
        assert any("current_staff_id" in repr(d.call) for d in route.dependant.dependencies)
    import inspect

    for module in (roadmap_service, student_routes):
        assert "update_queue.pending" not in inspect.getsource(module)

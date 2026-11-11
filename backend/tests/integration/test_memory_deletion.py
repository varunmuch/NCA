"""
Deleting things through the app removes their memory: a conversation (the app's own service
function) and a whole student (ORM session as cie_app). Needs the dev database; throwaway students.
"""

import asyncio

import pytest
from sqlalchemy import text

from app.memory import store
from tests.integration.test_memory_store import APP, NOW, OWNER, world

pytestmark = pytest.mark.skipif(not (APP and OWNER), reason="needs CIE_TEST_APP_URL and CIE_TEST_OWNER_URL")


async def count(db, table, sid):
    return (await db.execute(text(f"SELECT count(*) FROM {table} WHERE student_id = :s"), {"s": sid})).scalar_one()


async def seed(app, s):
    """One turn, one summary, settings, a retrieval record and a job-free event trail for the student."""
    async with store.student_scope(app, s["id"]) as db:
        turn = await store.add_turn(db, s["id"], s["conv"], s["msgs"][0], s["msgs"][1], "a turn", NOW)
        await store.add_summary(db, s["id"], s["conv"], "a summary", NOW)
        await store.set_retention(db, s["id"], 365)
        await store.record_retrieval(db, s["id"], s["msgs"][1], "memory", [{"id": turn, "score": 0.5}], used_ids=[turn])


def test_deleting_a_conversation_removes_its_memory_chunks(monkeypatch):
    from app.services import conversation_service as cs

    async def go():
        async with world("a", "b") as (app, owner, w):
            a, b = w["a"], w["b"]
            await seed(app, a)
            await seed(app, b)
            monkeypatch.setattr(cs, "AsyncSessionLocal", app)  # the app role, not the owner

            await cs.delete_conversation(a["id"], a["conv"])

            async with owner() as db:
                assert await count(db, "memory_chunks", a["id"]) == 0
                assert await count(db, "memory_chunks", b["id"]) == 2  # nobody else's memory is touched
    asyncio.run(go())


def test_deleting_a_student_removes_all_their_memory_data():
    from app.db.models import Student

    async def go():
        async with world("a", "b") as (app, owner, w):
            a, b = w["a"], w["b"]
            await seed(app, a)
            await seed(app, b)

            async with app() as db, db.begin():
                await db.delete(await db.get(Student, a["id"]))

            async with owner() as db:
                for table in ("memory_chunks", "memory_settings", "memory_events", "memory_retrievals"):
                    assert await count(db, table, a["id"]) == 0, table
                assert await count(db, "memory_chunks", b["id"]) == 2
    asyncio.run(go())

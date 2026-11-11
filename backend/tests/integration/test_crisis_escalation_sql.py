"""The escalation SQL on a real migrated database: K care turns make one notice, staff list and acknowledge it.
Throwaway students only; the single state row is restored afterwards."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.core import config
from app.services import escalation_service as esc
from tests.integration.test_memory_store import APP, OWNER, world

pytestmark = pytest.mark.skipif(not (APP and OWNER), reason="needs CIE_TEST_APP_URL and CIE_TEST_OWNER_URL (a migrated pgvector database)")


def test_k_care_turns_make_one_notice_that_staff_can_acknowledge(monkeypatch):
    async def go():
        async with world("a", "b") as (app, owner, w):
            a, b = w["a"]["id"], w["b"]["id"]
            monkeypatch.setattr(esc, "AsyncSessionLocal", app)
            monkeypatch.setattr(config.settings, "CRISIS_ESCALATION_ENABLED", True)
            monkeypatch.setattr(config.settings, "ESCALATION_CARE_TURNS", 3)

            async with owner() as db, db.begin():
                before = (await db.execute(text("SELECT enabled, enabled_at FROM crisis_escalation_state WHERE id = 1"))).first()

            try:
                now = datetime.now(UTC)
                results = [await esc.record_care_turn(a, crisis=False, now=now + timedelta(seconds=i)) for i in range(4)]
                assert results == [False, False, True, False]
                assert await esc.record_care_turn(b, crisis=False, now=now) is False  # another student's turns never count

                listed = [n for n in await esc.list_check_ins() if n["student_id"] in (a, b)]
                assert [n["student_id"] for n in listed] == [a]
                assert set(listed[0]) == {"id", "student_id", "student_name", "created_at", "text"}

                done = await esc.acknowledge(listed[0]["id"])
                assert done["id"] == listed[0]["id"] and await esc.acknowledge(listed[0]["id"]) is None
                assert [n for n in await esc.list_check_ins() if n["student_id"] == a] == []
            finally:
                async with owner() as db, db.begin():
                    await db.execute(text("TRUNCATE crisis_escalation_state"))
                    if before:
                        await db.execute(text("INSERT INTO crisis_escalation_state (id, enabled, enabled_at) VALUES (1, :e, :at)"), {"e": before[0], "at": before[1]})

    asyncio.run(go())

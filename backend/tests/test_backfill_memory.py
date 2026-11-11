"""Backfill: idempotent, resumable, per student inside student_scope, counts only, no text printed."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.memory import store
from scripts import backfill_memory as bf
from tests.memory_fakes import World, install

NOW = datetime.now(UTC)
SECRET = "my private worry about money"


def run(coro):
    return asyncio.run(coro)


def msg(id, role, content="x"):
    return SimpleNamespace(id=id, role=role, content=content)


def items(turns=1, summaries=1, facts=1, age_days=1):
    return bf.StudentItems(
        turns=[{"conversation_id": "c1", "first_id": 10 * i + 1, "last_id": 10 * i + 2, "question": SECRET, "reply": "ok", "at": NOW - timedelta(days=age_days)} for i in range(turns)],
        summaries=[{"conversation_id": "c1", "text": SECRET, "at": NOW}] * summaries,
        facts=[{"fact_id": 5, "label": "Interests", "value": SECRET, "at": NOW}] * facts,
    )


@pytest.fixture
def setup(monkeypatch, tmp_path):
    world = install(monkeypatch, World())
    data = {"a": items(), "b": items(turns=2), "c": items(turns=0, summaries=0, facts=0)}
    seen = []

    async def ids(factory, after):
        return [i for i in sorted(data) if after is None or i > after]

    async def load(db, sid):
        seen.append(sid)
        return data[sid]

    async def enabled(db, sid):
        return sid not in world.paused

    monkeypatch.setattr(bf, "list_student_ids", ids)
    monkeypatch.setattr(bf, "load_student_items", load)
    monkeypatch.setattr(store, "memory_enabled", enabled)
    return SimpleNamespace(world=world, data=data, seen=seen, ckpt=tmp_path / "ckpt.json", out=[])


def go(setup, **kw):
    return run(bf.run(object(), checkpoint=setup.ckpt, say=setup.out.append, **kw))


def test_pairs_questions_with_their_replies_and_skips_unanswered():
    pairs = bf.pair_turns([msg(1, "user"), msg(2, "assistant"), msg(3, "user"), msg(4, "user"), msg(5, "assistant"), msg(6, "user")])

    assert [(u.id, a.id) for u, a in pairs] == [(1, 2), (4, 5)]


def test_each_student_is_indexed_in_their_own_scope(setup):
    counts = go(setup)

    assert counts["students"] == 3 and counts["turns"] == 3 and counts["summaries"] == 2 and counts["facts"] == 2
    assert setup.world.scopes == ["a", "b", "c"]
    assert {c[1] for c in setup.world.calls if c[0] in ("add_turn", "add_summary", "upsert_fact")} == {"a", "b"}
    assert [c[1] for c in setup.world.calls if c[0] == "enqueue"] == ["a", "b"]  # nothing to embed for c


def test_dry_run_counts_and_writes_nothing(setup):
    counts = go(setup, dry_run=True)

    assert counts["turns"] == 3 and counts["facts"] == 2
    assert not [c for c in setup.world.calls if c[0] in ("add_turn", "add_summary", "upsert_fact", "enqueue")]
    assert not setup.ckpt.exists()


def test_resumes_after_the_checkpoint(setup):
    bf.save_checkpoint(setup.ckpt, {"last_student_id": "a", "counts": dict.fromkeys(bf.COUNT_KEYS, 0)})

    counts = go(setup)

    assert setup.seen == ["b", "c"] and counts["students"] == 2


def test_a_failed_student_is_retried_and_the_checkpoint_does_not_pass_them(setup):
    setup.world.fail["add_turn"] = RuntimeError(SECRET)

    counts = go(setup)

    assert counts["failed"] == 3 - 1  # c has nothing to write, so it succeeds
    assert bf.load_checkpoint(setup.ckpt)["last_student_id"] is None
    del setup.world.fail["add_turn"]
    setup.seen.clear()
    go(setup)
    assert setup.seen == ["a", "b", "c"]


def test_rerun_after_completion_does_nothing_more(setup):
    go(setup)
    setup.seen.clear()

    counts = go(setup)

    assert setup.seen == [] and counts["students"] == 3  # carried over from the checkpoint, no new work


def test_paused_students_are_skipped(setup):
    setup.world.paused.add("a")

    counts = go(setup)

    assert counts["paused"] == 1 and "a" not in {c[1] for c in setup.world.calls if c[0] == "add_turn"}


def test_retention_window_is_respected(setup, monkeypatch):
    setup.world.retention["a"] = 30
    setup.data["a"] = items(age_days=90)

    async def days(db, sid):
        return setup.world.retention.get(sid)

    monkeypatch.setattr(bf.memory_service, "_retention_days", days)
    counts = go(setup)

    assert counts["too_old"] == 1 and "a" not in {c[1] for c in setup.world.calls if c[0] == "add_turn"}


def test_output_and_logs_never_contain_text(setup, caplog, capsys):
    setup.world.fail["upsert_fact"] = RuntimeError(SECRET)

    go(setup)

    shown = "\n".join(setup.out) + caplog.text + capsys.readouterr().out + (setup.ckpt.read_text() if setup.ckpt.exists() else "")
    assert SECRET not in shown and "private worry" not in shown


# ---- crisis-net-v2 condition 12: sensitive flag matches the live path

def test_backfill_flags_care_turns_and_summaries_like_the_live_path(setup, monkeypatch):
    seen = {"turns": [], "summaries": []}

    async def add_turn(db, sid, conv, first, last, content, at, **kw):
        seen["turns"].append(kw.get("sensitive"))
        return 1

    async def add_summary(db, sid, conv, content, at, **kw):
        seen["summaries"].append((conv, kw.get("sensitive")))
        return 2

    monkeypatch.setattr(store, "add_turn", add_turn)
    monkeypatch.setattr(store, "add_summary", add_summary)

    def turn(i, question, conv):
        return {"conversation_id": conv, "first_id": 10 * i + 1, "last_id": 10 * i + 2, "question": question, "reply": "ok", "at": NOW}

    setup.data.clear()
    setup.data["a"] = bf.StudentItems(
        turns=[turn(0, "my dad hits me", "c-care"), turn(1, "what do nurses earn?", "c-care"), turn(2, "what do nurses earn?", "c-plain")],
        summaries=[{"conversation_id": "c-care", "text": "s", "at": NOW}, {"conversation_id": "c-plain", "text": "s", "at": NOW}],
    )
    go(setup)

    assert seen["turns"] == [True, False, False]
    assert seen["summaries"] == [("c-care", True), ("c-plain", False)]


def test_summary_is_flagged_when_an_unanswered_message_needs_care(setup, monkeypatch):
    seen = []

    async def add_summary(db, sid, conv, content, at, **kw):
        seen.append(kw.get("sensitive"))
        return 2

    monkeypatch.setattr(store, "add_summary", add_summary)
    setup.data.clear()
    setup.data["a"] = bf.StudentItems(summaries=[{"conversation_id": "c1", "text": "s", "at": NOW, "care": True}])
    go(setup)
    assert seen == [True]


import os  # noqa: E402

TEST_APP, TEST_OWNER = os.getenv("CIE_TEST_APP_URL"), os.getenv("CIE_TEST_OWNER_URL")


@pytest.mark.skipif(not (TEST_APP and TEST_OWNER), reason="needs the migrated dev database")
def test_rerun_raises_the_flag_on_an_unflagged_chunk_and_never_clears_it():
    from sqlalchemy import text

    from tests.integration.test_memory_store import world

    async def sensitive_of(app, sid, chunk_id):
        async with store.student_scope(app, sid) as db:
            return (await db.execute(text("SELECT sensitive FROM memory_chunks WHERE id = :i"), {"i": chunk_id})).scalar_one()

    async def go_():
        async with world("a") as (app, owner, w):
            a = w["a"]
            async with store.student_scope(app, a["id"]) as db:
                first = await store.add_turn(db, a["id"], a["conv"], a["msgs"][0], a["msgs"][1], "Student: my dad hits me\nCounselor: ok", NOW)
            assert await sensitive_of(app, a["id"], first) is False

            async with store.student_scope(app, a["id"]) as db:  # the re-run, now flagged
                again = await store.add_turn(db, a["id"], a["conv"], a["msgs"][0], a["msgs"][1], "Student: my dad hits me\nCounselor: ok", NOW, sensitive=True)
            assert again == first and await sensitive_of(app, a["id"], first) is True

            async with store.student_scope(app, a["id"]) as db:  # an unflagged re-run never clears it
                await store.add_turn(db, a["id"], a["conv"], a["msgs"][0], a["msgs"][1], "Student: my dad hits me\nCounselor: ok", NOW, sensitive=False)
            assert await sensitive_of(app, a["id"], first) is True

    run(go_())

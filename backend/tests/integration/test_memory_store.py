"""
Integration tests for the pgvector memory store. They need a real database, so they are
skipped unless these are set (see backend/db/memory_store/README.md):

  CIE_TEST_OWNER_URL  postgresql+asyncpg://...  owner/superuser, used to seed and clean up
  CIE_TEST_APP_URL    postgresql+asyncpg://...  the restricted cie_app role, used for everything the app does
"""

import asyncio
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.types import String

from app.memory import store
from app.memory.embedding import HashEmbedder

APP, OWNER = os.getenv("CIE_TEST_APP_URL"), os.getenv("CIE_TEST_OWNER_URL")
pytestmark = pytest.mark.skipif(not (APP and OWNER), reason="needs CIE_TEST_APP_URL and CIE_TEST_OWNER_URL (a migrated pgvector database)")

EMB = HashEmbedder(384)
NOW = datetime.now(timezone.utc)


@asynccontextmanager
async def world(*names):
    """Throwaway students, each with one conversation of six messages. Cleaned up afterwards."""
    app_engine, owner_engine = create_async_engine(APP, poolclass=NullPool), create_async_engine(OWNER, poolclass=NullPool)
    app, owner = async_sessionmaker(app_engine, expire_on_commit=False), async_sessionmaker(owner_engine, expire_on_commit=False)
    data = {}

    async with owner() as db, db.begin():
        for name in names:
            sid, conv = f"t-{name}-{uuid.uuid4().hex[:8]}", f"c-{uuid.uuid4().hex[:12]}"
            await db.execute(text("INSERT INTO students (id, created_at) VALUES (:id, now())"), {"id": sid})
            await db.execute(text("INSERT INTO conversations (id, student_id, title, created_at, updated_at) VALUES (:id, :s, 't', now(), now())"), {"id": conv, "s": sid})
            msgs = []
            for i in range(6):
                msgs.append((await db.execute(text(
                    "INSERT INTO messages (student_id, role, content, summarized, conversation_id, created_at) "
                    "VALUES (:s, :r, 'x', false, :c, now()) RETURNING id"), {"s": sid, "r": "user" if i % 2 == 0 else "assistant", "c": conv})).scalar_one())
            data[name] = {"id": sid, "conv": conv, "msgs": msgs}

    try:
        yield app, owner, data
    finally:
        ids = [d["id"] for d in data.values()]
        async with owner() as db, db.begin():
            await db.execute(text("DELETE FROM students WHERE id = ANY(:ids)").bindparams(bindparam("ids", type_=ARRAY(String))), {"ids": ids})
        await app_engine.dispose()
        await owner_engine.dispose()


async def index_turns(app, student, texts, when=None, embed=True):
    """Add one turn per text (message pairs 0-1, 2-3, 4-5 of the student's conversation), then embed them like the worker would."""
    ids = []
    async with store.student_scope(app, student["id"]) as db:
        for i, content in enumerate(texts):
            first = student["msgs"][(2 * i) % 6]
            last = student["msgs"][(2 * i) % 6 + 1]
            ids.append(await store.add_turn(db, student["id"], student["conv"], first, last, content, (when or NOW) - timedelta(minutes=len(texts) - i)))
    if embed:
        await embed_pending(app, student)
    return ids


async def embed_pending(app, student):
    async with store.student_scope(app, student["id"]) as db:
        pending = await store.pending_embeddings(db, student["id"])
        vectors = await EMB.embed([content for _, content in pending])
        for (chunk_id, _), vec in zip(pending, vectors, strict=True):
            await store.set_embedding(db, student["id"], chunk_id, vec, EMB.model)


async def ask(app, student, query, **kw):
    async with store.student_scope(app, student["id"]) as db:
        return await store.search(db, student["id"], (await EMB.embed([query]))[0], query, EMB.model, **kw)


def run(coro):
    return asyncio.run(coro)


def test_students_cannot_see_each_other():
    async def go():
        async with world("a", "b") as (app, owner, w):
            await index_turns(app, w["a"], ["I love marine biology and scuba diving"])
            await index_turns(app, w["b"], ["I want to become a nurse and work in a hospital"])

            hits = await ask(app, w["a"], "marine biology")
            assert [h.content for h in hits] == ["I love marine biology and scuba diving"]

            # Wall 2: inside student A's scope the table itself only shows A's rows.
            async with store.student_scope(app, w["a"]["id"]) as db:
                assert (await db.execute(text("SELECT count(*) FROM memory_chunks"))).scalar_one() == 1
                # Asking for B's data by name returns nothing, from the function and from raw SQL.
                assert await store.search(db, w["b"]["id"], None, "nurse hospital", EMB.model) == []
                assert (await db.execute(text("SELECT count(*) FROM memory_chunks WHERE student_id = :s"), {"s": w["b"]["id"]})).scalar_one() == 0

            # Writing for another student is refused by the database.
            with pytest.raises(DBAPIError):
                async with store.student_scope(app, w["a"]["id"]) as db:
                    await store.add_turn(db, w["b"]["id"], w["b"]["conv"], w["b"]["msgs"][0], w["b"]["msgs"][1], "planted", NOW)

            # No scope at all means no rows.
            async with app() as db:
                assert (await db.execute(text("SELECT count(*) FROM memory_chunks"))).scalar_one() == 0
    run(go())


def test_hybrid_search_finds_the_right_memory():
    async def go():
        async with world("a") as (app, owner, w):
            await index_turns(app, w["a"], [
                "Tell me about marine biology careers and ocean research",
                "How do I raise my GPA to qualify for scholarships",
                "I volunteer at the animal shelter on weekends",
                "What does a nurse practitioner do every day",
            ])
            top = (await ask(app, w["a"], "volunteering at an animal shelter"))[0]
            assert "shelter" in top.content and top.vec_rank == 1 and top.similarity > 0.3
            assert "GPA" in (await ask(app, w["a"], "raise my GPA for scholarships"))[0].content

            # A chunk still waiting for its vector is found by keywords alone.
            await index_turns(app, w["a"], ["Our robotics club meets on Thursdays"] * 1 + ["filler a", "filler b", "robotics team lead"], embed=False)
            hits = await ask(app, w["a"], "robotics club")
            robotic = [h for h in hits if "robotics" in h.content]
            assert robotic and all(h.vec_rank is None and h.txt_rank is not None for h in robotic)

            # No query vector (embedder down): text search still answers.
            async with store.student_scope(app, w["a"]["id"]) as db:
                fallback = await store.search(db, w["a"]["id"], None, "marine biology ocean", EMB.model)
            assert fallback and "marine" in fallback[0].content and fallback[0].vec_rank is None
    run(go())


def test_vectors_from_another_model_are_ignored():
    async def go():
        async with world("a") as (app, owner, w):
            ids = await index_turns(app, w["a"], ["I want to study marine biology"], embed=False)
            async with store.student_scope(app, w["a"]["id"]) as db:
                vec = (await EMB.embed(["I want to study marine biology"]))[0]
                await store.set_embedding(db, w["a"]["id"], ids[0], vec, "some-other-model")
            hits = await ask(app, w["a"], "I want to study marine biology")
            assert hits and hits[0].vec_rank is None, "a vector from a different model must not be compared"
    run(go())


def test_reindexing_is_idempotent_and_memory_can_be_paused():
    async def go():
        async with world("a") as (app, owner, w):
            s = w["a"]
            async with store.student_scope(app, s["id"]) as db:
                first = await store.add_turn(db, s["id"], s["conv"], s["msgs"][0], s["msgs"][1], "same turn", NOW)
                again = await store.add_turn(db, s["id"], s["conv"], s["msgs"][0], s["msgs"][1], "same turn", NOW)
                assert first == again
                assert (await db.execute(text("SELECT count(*) FROM memory_chunks"))).scalar_one() == 1

                await store.set_enabled(db, s["id"], False)
                assert await store.add_turn(db, s["id"], s["conv"], s["msgs"][2], s["msgs"][3], "while paused", NOW) is None
                assert await store.search(db, s["id"], None, "same turn", EMB.model) == []
                await store.set_enabled(db, s["id"], True)
                assert await store.add_turn(db, s["id"], s["conv"], s["msgs"][2], s["msgs"][3], "after resume", NOW) is not None
                events = [r[0] for r in (await db.execute(text("SELECT event FROM memory_events ORDER BY id"))).all()]
                assert events.count("paused") == 1 and events.count("resumed") == 1
    run(go())


def test_history_keeps_old_versions_but_search_does_not():
    async def go():
        async with world("a") as (app, owner, w):
            s = w["a"]
            async with owner() as db, db.begin():
                fact = (await db.execute(text(
                    "INSERT INTO student_facts (student_id, category, value, status, source_type, created_at, updated_at) "
                    "VALUES (:s, 'interests', 'marine biology', 'confirmed', 'chat', now(), now()) RETURNING id"), {"s": s["id"]})).scalar_one()
            async with store.student_scope(app, s["id"]) as db:
                s1 = await store.add_summary(db, s["id"], s["conv"], "The student explored marine biology careers.", NOW - timedelta(days=2))
                s2 = await store.add_summary(db, s["id"], s["conv"], "The student explored marine biology and chose to apply to oceanography programs.", NOW)
                f1 = await store.upsert_fact(db, s["id"], fact, "Interested in marine biology", NOW - timedelta(days=2))
                f2 = await store.upsert_fact(db, s["id"], fact, "Interested in oceanography", NOW)
                assert len({s1, s2, f1, f2}) == 4

            await embed_pending(app, s)
            summaries = await ask(app, s, "marine biology careers", types=["summary"])
            assert [h.id for h in summaries] == [s2]
            assert [h.id for h in await ask(app, s, "interested in marine biology", types=["fact"])] == [f2]

            async with store.student_scope(app, s["id"]) as db:
                full = await store.history(db, s["id"])
                assert {c["id"]: c["status"] for c in full} == {s1: "superseded", s2: "active", f1: "superseded", f2: "active"}
                assert [c["id"] for c in await store.history(db, s["id"], include_superseded=False)] == [s2, f2] or \
                       {c["id"] for c in await store.history(db, s["id"], include_superseded=False)} == {s2, f2}
                assert await store.retire_fact(db, s["id"], fact) == 1
    run(go())


def test_forgetting_deletes_the_memory_and_logs_without_text():
    async def go():
        async with world("a") as (app, owner, w):
            s = w["a"]
            ids = await index_turns(app, s, ["my secret plan to apply early", "I like robotics"])
            async with store.student_scope(app, s["id"]) as db:
                assert await store.forget(db, s["id"], ids[0]) is True
                assert await store.forget(db, s["id"], ids[0]) is False
                logged = (await db.execute(text("SELECT event, detail::text FROM memory_events WHERE event = 'forgotten'"))).all()
                assert len(logged) == 1 and "secret" not in logged[0][1]
                assert await store.forget_all(db, s["id"]) == 1
            assert await ask(app, s, "secret plan") == []
            # The raw chat message is untouched: only the memory of it was removed.
            async with owner() as db:
                assert (await db.execute(text("SELECT count(*) FROM messages WHERE student_id = :s"), {"s": s["id"]})).scalar_one() == 6
    run(go())


def test_turns_already_in_the_prompt_are_skipped():
    async def go():
        async with world("a") as (app, owner, w):
            s = w["a"]
            await index_turns(app, s, ["marine biology first question", "marine biology second question", "marine biology third question"])
            everything = await ask(app, s, "marine biology")
            assert len(everything) == 3
            floor = s["msgs"][2]
            trimmed = await ask(app, s, "marine biology", conversation_id=s["conv"], recent_floor_message_id=floor)
            assert all(h.last_message_id < floor for h in trimmed) and len(trimmed) == 1
    run(go())


def test_deleting_a_conversation_or_a_student_removes_their_chunks():
    async def go():
        async with world("a", "b") as (app, owner, w):
            await index_turns(app, w["a"], ["about a"])
            await index_turns(app, w["b"], ["about b"])
            async with owner() as db, db.begin():
                await db.execute(text("DELETE FROM conversations WHERE id = :c"), {"c": w["a"]["conv"]})
                assert (await db.execute(text("SELECT count(*) FROM memory_chunks WHERE student_id = :s"), {"s": w["a"]["id"]})).scalar_one() == 0
                assert (await db.execute(text("SELECT count(*) FROM memory_chunks WHERE student_id = :s"), {"s": w["b"]["id"]})).scalar_one() == 1
                await db.execute(text("DELETE FROM students WHERE id = :s"), {"s": w["b"]["id"]})
                assert (await db.execute(text("SELECT count(*) FROM memory_chunks WHERE student_id = :s"), {"s": w["b"]["id"]})).scalar_one() == 0
                assert (await db.execute(text("SELECT count(*) FROM memory_events WHERE student_id = :s"), {"s": w["b"]["id"]})).scalar_one() == 0
    run(go())


def test_retention_sweep_respects_student_settings_and_pins():
    async def go():
        async with world("a") as (app, owner, w):
            s = w["a"]
            old = await index_turns(app, s, ["old thing one", "old thing two"], when=NOW - timedelta(days=90))
            async with store.student_scope(app, s["id"]) as db:
                await store.set_retention(db, s["id"], 30)
                recent = await store.add_turn(db, s["id"], s["conv"], s["msgs"][4], s["msgs"][5], "recent thing", NOW)
            async with owner() as db, db.begin():
                await db.execute(text("UPDATE memory_chunks SET pinned = true WHERE id = :id"), {"id": old[0]})
                assert (await db.execute(text("SELECT sweep_expired_memory()"))).scalar_one() == 1
                left = {r[0] for r in (await db.execute(text("SELECT id FROM memory_chunks WHERE student_id = :s"), {"s": s["id"]})).all()}
                assert left == {old[0], recent}
                assert (await db.execute(text("SELECT count(*) FROM memory_events WHERE student_id = :s AND event = 'expired'"), {"s": s["id"]})).scalar_one() == 1
    run(go())


def test_shared_knowledge_search_and_read_only_access():
    async def go():
        async with world("a") as (app, owner, w):
            marker = uuid.uuid4().hex[:8]
            rows = [("careers", f"marine-biologist-{marker}", "overview", "Marine Biologist", "Marine biologists study ocean life, coral reefs and fish populations."),
                    ("careers", f"nurse-{marker}", "overview", "Registered Nurse", "Registered nurses care for patients in hospitals and clinics."),
                    ("colleges", f"uwf-{marker}", "programs", "University of West Florida", "Offers a marine biology program and oceanography research on the Gulf coast.")]
            async with owner() as db, db.begin():
                for corpus, entity, kind, title, content in rows:
                    vec = (await EMB.embed([title + " " + content]))[0]
                    await db.execute(text("""
                        INSERT INTO knowledge_chunks (corpus, entity_id, chunk_kind, title, content, content_hash, embedding, embedding_model, source, as_of)
                        VALUES (:c, :e, :k, :t, :content, :h, CAST(:v AS vector), :m, 'test', current_date)"""),
                        {"c": corpus, "e": entity, "k": kind, "t": title, "content": content, "h": store.chunk_hash(corpus, [entity, kind], content), "v": store.vec_literal(vec), "m": EMB.model})
            try:
                async with app() as db:
                    q = "who studies coral reefs and ocean life"
                    hits = await store.search_knowledge(db, (await EMB.embed([q]))[0], q, EMB.model, k=3)
                    mine = [h for h in hits if marker in h["entity_id"]]
                    assert mine and mine[0]["title"] == "Marine Biologist" and mine[0]["url"] is None
                    only_colleges = await store.search_knowledge(db, (await EMB.embed([q]))[0], q, EMB.model, k=5, corpora=["colleges"])
                    assert all(h["corpus"] == "colleges" for h in only_colleges)
                with pytest.raises(DBAPIError):  # the app role can read shared knowledge but never write it
                    async with app() as db, db.begin():
                        await db.execute(text("INSERT INTO knowledge_chunks (corpus, entity_id, chunk_kind, title, content, content_hash, source, as_of) VALUES ('x','x','x','x','x','\\x00','x', current_date)"))
            finally:
                async with owner() as db, db.begin():
                    await db.execute(text("DELETE FROM knowledge_chunks WHERE entity_id LIKE :m"), {"m": f"%{marker}"})
    run(go())


def test_retrievals_are_logged_without_text():
    async def go():
        async with world("a") as (app, owner, w):
            s = w["a"]
            await index_turns(app, s, ["marine biology plans", "scholarship deadlines"])
            hits = await ask(app, s, "marine biology")
            async with store.student_scope(app, s["id"]) as db:
                await store.record_retrieval(db, s["id"], s["msgs"][1], "memory", hits, used_ids=[hits[0].id])
                rows = (await db.execute(text("SELECT rank, used FROM memory_retrievals ORDER BY rank"))).all()
                assert rows[0] == (1, True) and all(r[1] is False for r in rows[1:])
                cols = {r[0] for r in (await db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'memory_retrievals'"))).all()}
                assert "content" not in cols
    run(go())


def test_forgotten_sources_stay_forgotten_and_history_hides_expired():
    async def go():
        async with world("a", "b") as (app, owner, w):
            s = w["a"]
            ids = await index_turns(app, s, ["keep this one", "forget this one"])
            async with store.student_scope(app, s["id"]) as db:
                assert await store.forget(db, s["id"], ids[1])
                # the same source again (what a backfill re-run would do) is refused
                assert await store.add_turn(db, s["id"], s["conv"], s["msgs"][2], s["msgs"][3], "forget this one", NOW) is None
                assert await store.forget_all(db, s["id"]) == 1
                assert await store.add_turn(db, s["id"], s["conv"], s["msgs"][0], s["msgs"][1], "old again", NOW - timedelta(hours=1)) is None
                assert await store.add_turn(db, s["id"], s["conv"], s["msgs"][4], s["msgs"][5], "brand new", NOW + timedelta(minutes=1)) is not None
            s = w["b"]
            await index_turns(app, s, ["ancient note"], when=NOW - timedelta(days=90))
            async with store.student_scope(app, s["id"]) as db:
                await store.set_retention(db, s["id"], 30)
                assert "ancient note" not in [h["content"] for h in await store.history(db, s["id"])]
                assert "ancient note" not in [h["content"] for h in await store.export_memory(db, s["id"])]
                assert await store.sweep_student(db, s["id"]) == 1
    run(go())


def test_history_cursor_does_not_skip_rows_with_the_same_time():
    async def go():
        async with world("a") as (app, owner, w):
            s = w["a"]
            async with store.student_scope(app, s["id"]) as db:
                for i, text_ in enumerate(["one", "two", "three"]):
                    await store.add_turn(db, s["id"], s["conv"], s["msgs"][i], s["msgs"][i + 1], text_, NOW)  # identical occurred_at
            seen, cursor = [], (None, None)
            while True:
                async with store.student_scope(app, s["id"]) as db:
                    page = await store.history(db, s["id"], limit=1, before=cursor[0], before_id=cursor[1])
                if not page:
                    break
                seen.append(page[0]["content"])
                cursor = (page[0]["occurred_at"], page[0]["id"])
            assert sorted(seen) == ["one", "three", "two"]
    run(go())


def test_sensitive_turns_are_flagged_recalled_for_their_student_only_and_forgotten():
    async def go():
        async with world("a", "b") as (app, owner, w):
            a, b = w["a"], w["b"]
            async with store.student_scope(app, a["id"]) as db:
                hard = await store.add_turn(db, a["id"], a["conv"], a["msgs"][0], a["msgs"][1], "Student: feeling hopeless about school\nCounselor: I am here", NOW, sensitive=True)
                plain = await store.add_turn(db, a["id"], a["conv"], a["msgs"][2], a["msgs"][3], "Student: school robotics club", NOW)
            await embed_pending(app, a)
            hits = {h.id: h.sensitive for h in await ask(app, a, "school")}
            assert hits == {hard: True, plain: False}
            assert await ask(app, b, "hopeless school") == []
            async with store.student_scope(app, a["id"]) as db:
                assert await store.forget(db, a["id"], hard) is True
                assert await store.forget_all(db, a["id"]) == 1
            assert await ask(app, a, "hopeless") == []
    run(go())

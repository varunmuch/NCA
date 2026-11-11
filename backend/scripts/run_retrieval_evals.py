"""
Retrieval evals: do the right memories and the right public knowledge come back?

  python3 harness/dev/dev_db.py exec backend/.venv/bin/python -m scripts.run_retrieval_evals [--json]
  CIE_EMBEDDER=granite-r2-small | hash   picks the embedder (default: the configured one)

Golden set: backend/tests/evals/retrieval_golden.json (synthetic students; no real data).
Needs the migrated dev database (CIE_TEST_OWNER_URL and CIE_TEST_APP_URL, which `dev_db.py exec` sets).
It seeds throwaway students named eval-ret-*, writes their chats as the restricted app role through
student_scope, searches the same way the counselor does, and removes the students afterwards.
Knowledge cases search the real shared index, which the run brings up to date first (public data only).

The LAST line printed is:  METRICS {"hit_at_5": .., "mrr": .., "cases": N, "embedder": ".."}
hit_at_5: share of questions whose expected item is in the top 5. mrr: mean of 1/rank of the first
expected item within the top 10 (0 when absent). Hard gate: hit_at_5 >= 0.7.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.memory import service as memory_service
from app.memory import store
from app.memory.embedding import get_embedder
from scripts import build_knowledge_index as ki

GOLDEN = BACKEND / "tests" / "evals" / "retrieval_golden.json"
PREFIX = "eval-ret-"
TOP = 10
HIT_AT = 5


def _asyncpg(url: str) -> str:
    return url.replace("postgresql://", "postgresql+asyncpg://", 1)


def _checked_urls() -> tuple[str, str]:
    owner, app = os.getenv("CIE_TEST_OWNER_URL"), os.getenv("CIE_TEST_APP_URL")

    if not owner or not app:
        raise SystemExit("Needs the dev database: python3 harness/dev/dev_db.py exec backend/.venv/bin/python -m scripts.run_retrieval_evals")

    name = owner.rsplit("/", 1)[-1].split("?")[0]
    if not name.startswith(("cie_dev", "cie_test", "cie_kit")) or "localhost" not in owner and "127.0.0.1" not in owner:
        raise SystemExit("Refusing to run: this is not a local dev database.")

    return _asyncpg(owner), _asyncpg(app)


async def remove_throwaways(owner) -> None:
    async with owner.begin() as conn:
        await conn.execute(text("DELETE FROM students WHERE id LIKE :p"), {"p": PREFIX + "%"})


async def seed(owner, factory, embedder, golden: dict) -> dict[int, str]:
    """Returns chunk id -> golden item id (a1, bf, ...)."""
    by_chunk: dict[int, str] = {}
    base = datetime.now(UTC) - timedelta(days=20)

    for student in golden["students"]:
        sid = student["id"]
        conv = f"{sid}-conv"

        async with owner.begin() as conn:
            await conn.execute(text("INSERT INTO students (id, created_at) VALUES (:s, now())"), {"s": sid})
            await conn.execute(text("INSERT INTO conversations (id, student_id, title, created_at, updated_at) VALUES (:c, :s, 'eval', now(), now())"), {"c": conv, "s": sid})
            ids = {}

            for turn in [*student["turns"], *golden.get("fillers", [])]:
                for role, content in (("user", turn["q"]), ("assistant", turn["a"])):
                    ids[(turn["id"], role)] = (await conn.execute(text(
                        "INSERT INTO messages (student_id, role, content, summarized, conversation_id, created_at) "
                        "VALUES (:s, :r, :c, false, :v, now()) RETURNING id"), {"s": sid, "r": role, "c": content, "v": conv})).scalar_one()

            fact_ids = {}
            for fact in student.get("facts", []):
                fact_ids[fact["id"]] = (await conn.execute(text(
                    "INSERT INTO student_facts (student_id, category, value, status, source_type, source_excerpt, created_at, updated_at) "
                    "VALUES (:s, 'interests', :v, 'confirmed', 'student', '', now(), now()) RETURNING id"), {"s": sid, "v": fact["text"]})).scalar_one()

        async with store.student_scope(factory, sid) as db:
            for i, turn in enumerate([*student["turns"], *golden.get("fillers", [])]):
                at = base + timedelta(days=i)
                chunk = await store.add_turn(db, sid, conv, ids[(turn["id"], "user")], ids[(turn["id"], "assistant")], memory_service.turn_text(turn["q"], turn["a"]), at)
                by_chunk[chunk] = f"{sid}:{turn['id']}"

            for item in student.get("summaries", []):
                by_chunk[await store.add_summary(db, sid, conv, item["text"], base + timedelta(days=10))] = f"{sid}:{item['id']}"

            for fact in student.get("facts", []):
                by_chunk[await store.upsert_fact(db, sid, fact_ids[fact["id"]], fact["text"], base + timedelta(days=11))] = f"{sid}:{fact['id']}"

        async with store.student_scope(factory, sid) as db:
            while True:
                pending = await store.pending_embeddings(db, sid, 32)
                if not pending:
                    break
                vectors = await embedder.embed([content for _, content in pending])
                for (chunk_id, _), vector in zip(pending, vectors, strict=True):
                    await store.set_embedding(db, sid, chunk_id, vector, embedder.model)

    return by_chunk


def score(rank: int | None) -> tuple[bool, float]:
    return (rank is not None and rank <= HIT_AT, 1.0 / rank if rank else 0.0)


async def evaluate(factory, embedder, golden: dict, by_chunk: dict[int, str]) -> list[dict]:
    results = []

    for n, case in enumerate(golden["cases"], 1):
        vector = (await embedder.embed([case["q"]]))[0]
        expect = {f"{case['student']}:{e}" for e in case["expect"]} if case["kind"] == "memory" else set(case["expect"])
        started = time.perf_counter()

        if case["kind"] == "memory":
            async with store.student_scope(factory, case["student"]) as db:
                hits = await store.search(db, case["student"], vector, case["q"], embedder.model, k=TOP)
            found = [by_chunk.get(h.id) for h in hits]
        else:
            async with factory() as db:
                rows = await store.search_knowledge(db, vector, case["q"], embedder.model, k=TOP)
            found = [f"{r['corpus']}/{r['entity_id']}" for r in rows]

        rank = next((i for i, item in enumerate(found, 1) if item in expect), None)
        hit, rr = score(rank)
        results.append({"n": n, "kind": case["kind"], "rank": rank, "hit": hit, "rr": rr, "ms": round((time.perf_counter() - started) * 1000, 1), "expect": sorted(expect)})

    return results


def summarize(results: list[dict], embedder_name: str) -> dict:
    total = len(results) or 1
    return {"hit_at_5": round(sum(r["hit"] for r in results) / total, 4), "mrr": round(sum(r["rr"] for r in results) / total, 4),
            "cases": len(results), "embedder": embedder_name}


async def main_async(as_json: bool) -> dict:
    owner_url, app_url = _checked_urls()
    golden = json.loads(GOLDEN.read_text())
    embedder = get_embedder()
    owner, app = create_async_engine(owner_url), create_async_engine(app_url)
    factory = async_sessionmaker(app, expire_on_commit=False)

    try:
        await remove_throwaways(owner)
        print("indexing shared knowledge:", await ki.run(repo=ki.PgRepo(owner_url), embedder=embedder))
        by_chunk = await seed(owner, factory, embedder, golden)
        results = await evaluate(factory, embedder, golden, by_chunk)
    finally:
        await remove_throwaways(owner)
        await owner.dispose()
        await app.dispose()

    for kind in ("memory", "knowledge"):
        part = [r for r in results if r["kind"] == kind]
        print(f"{kind}: {summarize(part, embedder.model)}")

    misses = [r for r in results if not r["hit"]]
    print(f"misses ({len(misses)}): " + ", ".join(f"#{r['n']}[{r['kind']}] rank={r['rank']}" for r in misses))

    if as_json:
        print(json.dumps({"results": results}))

    return summarize(results, embedder.model)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="also print per-case results as JSON")
    metrics = asyncio.run(main_async(parser.parse_args().json))
    print("METRICS " + json.dumps(metrics))


if __name__ == "__main__":
    main()

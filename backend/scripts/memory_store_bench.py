"""
Measure the memory store on synthetic data, so the design is checked, not assumed.

  CIE_TEST_OWNER_URL=... CIE_TEST_APP_URL=... python -m scripts.memory_store_bench [--students 30] [--chunks 2000] [--queries 150] [--keep] [--metrics] [--skip-hnsw]
  (or: python3 harness/dev/dev_db.py bench ...)

Needs a migrated pgvector database. Writes rows for students named bench-NNN and removes them
at the end (pass --keep to leave them). Reports:
  1. search_memory latency (what a chat turn pays), as the restricted app role
  2. table and index size per chunk
  3. why memory_chunks has no approximate index: what happens to a filtered HNSW search
"""

import argparse
import asyncio
import json
import os
import random
import statistics
import time

import asyncpg

DIM = 384
WORDS = ("marine biology nurse scholarship gpa college robotics career engineer teacher art music volunteer hospital coding "
         "internship essay deadline major tuition physics chemistry math scuba coral ocean florida university").split()


def dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


def vec(dim: int) -> str:
    # Benchmark data only; nothing here needs cryptographic randomness.
    return "[" + ",".join(f"{random.gauss(0, 1):.4f}" for _ in range(dim)) + "]"  # noqa: S311


def pct(values: list[float], p: float) -> float:
    return sorted(values)[min(len(values) - 1, int(len(values) * p))]


SEED_SQL = """
    INSERT INTO memory_chunks (student_id, source_type, conversation_id, content, content_hash, embedding, embedding_model, occurred_at)
    SELECT $1::varchar, 'summary', $2::varchar,
           (SELECT string_agg(($4::text[])[1 + floor(random() * array_length($4::text[], 1))::int], ' ')
            FROM generate_series(1, 25) x WHERE g.n IS NOT NULL),
           sha256(convert_to($1::text || ':' || g.n::text, 'UTF8')),
           (SELECT array_agg((random() - 0.5)::real) FROM generate_series(1, $5::int) d WHERE g.n IS NOT NULL)::vector,
           'bench', now() - (random() * 180 || ' days')::interval
    FROM generate_series(1, $3::int) g(n)
"""


async def seed(owner, students: int, chunks: int) -> None:
    for i in range(students):
        sid, conv = f"bench-{i:03d}", f"bench-conv-{i:03d}"
        await owner.execute("INSERT INTO students (id, created_at) VALUES ($1, now()) ON CONFLICT DO NOTHING", sid)
        await owner.execute("INSERT INTO conversations (id, student_id, title, created_at, updated_at) VALUES ($1, $2, 'bench', now(), now()) ON CONFLICT DO NOTHING", conv, sid)
        await owner.execute(SEED_SQL, sid, conv, chunks, WORDS, DIM)
    await owner.execute("ANALYZE memory_chunks")


async def latency(app, students: int, queries: int) -> list[float]:
    times = []  # random choices below are benchmark data, not security-sensitive
    for _ in range(queries):
        sid = f"bench-{random.randrange(students):03d}"  # noqa: S311 (benchmark data)
        started = time.perf_counter()
        async with app.transaction():
            await app.execute("SELECT set_config('app.student_id', $1, true)", sid)
            await app.fetch("SELECT * FROM search_memory($1, $2::vector, $3, 'bench', 6)", sid, vec(DIM), " ".join(random.sample(WORDS, 2)))
        times.append((time.perf_counter() - started) * 1000)
    return times


async def filtered_hnsw(owner, students: int, trials: int) -> dict:
    """What a student-filtered search does when the planner uses an approximate index over ALL students."""
    started = time.perf_counter()
    await owner.execute("CREATE INDEX bench_hnsw ON memory_chunks USING hnsw (embedding vector_cosine_ops)")
    build = time.perf_counter() - started
    await owner.execute("ANALYZE memory_chunks")
    sql = "SELECT id FROM memory_chunks WHERE student_id = $1 AND status = 'active' ORDER BY embedding <=> $2::vector LIMIT 6"
    plan = "\n".join(r[0] for r in await owner.fetch("EXPLAIN " + sql, "bench-000", vec(DIM)))
    out = {"build_s": build, "planner_uses_hnsw": "bench_hnsw" in plan, "short": 0, "short_iter": 0}

    for _ in range(trials):
        sid, q = f"bench-{random.randrange(students):03d}", vec(DIM)  # noqa: S311 (benchmark data)
        for setting, key in (("off", "short"), ("relaxed_order", "short_iter")):
            async with owner.transaction():
                await owner.execute(f"SET LOCAL hnsw.iterative_scan = '{setting}'")
                out[key] += len(await owner.fetch(sql, sid, q)) < 6
    await owner.execute("DROP INDEX bench_hnsw")
    return out


async def main(a) -> None:
    owner, app = await asyncpg.connect(dsn(os.environ["CIE_TEST_OWNER_URL"])), await asyncpg.connect(dsn(os.environ["CIE_TEST_APP_URL"]))
    metrics: dict[str, float] = {}
    try:
        await owner.execute("VACUUM FULL memory_chunks")  # dev database: compact first so the size figure is not inflated by old deleted rows
        t = time.perf_counter()
        await seed(owner, a.students, a.chunks)
        total = a.students * a.chunks
        print(f"seeded {total:,} chunks ({a.students} students x {a.chunks:,}) in {time.perf_counter() - t:.0f}s, {DIM} dimensions")

        await latency(app, a.students, 10)
        times = await latency(app, a.students, a.queries)
        metrics["search_p50_ms"], metrics["search_p95_ms"] = round(statistics.median(times), 1), round(pct(times, .95), 1)
        print(f"search_memory over one student's {a.chunks:,} chunks: p50 {metrics['search_p50_ms']} ms, p95 {metrics['search_p95_ms']} ms, max {max(times):.1f} ms ({a.queries} queries)")

        size = await owner.fetchrow("SELECT pg_total_relation_size('memory_chunks') AS total")
        metrics["bytes_per_chunk"] = round(size["total"] / total)
        print(f"memory_chunks: {metrics['bytes_per_chunk']:,} bytes per chunk including indexes and TOAST ({size['total'] / 1e6:,.0f} MB total)")

        if not a.skip_hnsw:
            trials = 40
            r = await filtered_hnsw(owner, a.students, trials)
            metrics["filtered_hnsw_short"] = r["short"]
            print(f"filtered HNSW (one index over all {a.students} students, build {r['build_s']:.0f}s; planner chooses it by default: {r['planner_uses_hnsw']}):")
            print(f"  default settings:    {r['short']}/{trials} student-filtered searches returned fewer than 6 rows")
            print(f"  with iterative scan: {r['short_iter']}/{trials} returned fewer than 6 rows")
            print("  (recall is not reported: synthetic vectors do not behave like real embeddings; measure it on your own data)")
    finally:
        await owner.execute("DROP INDEX IF EXISTS bench_hnsw")
        if not a.keep:
            await owner.execute("DELETE FROM students WHERE id LIKE 'bench-%'")
            await owner.execute("VACUUM FULL memory_chunks")
        await owner.close()
        await app.close()
    if a.metrics:
        print("METRICS " + json.dumps(metrics))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--students", type=int, default=30)
    p.add_argument("--chunks", type=int, default=2000)
    p.add_argument("--queries", type=int, default=150)
    p.add_argument("--keep", action="store_true")
    p.add_argument("--metrics", action="store_true", help="print a final METRICS line for the phase gate")
    p.add_argument("--skip-hnsw", action="store_true", help="skip the slow filtered-HNSW experiment")
    asyncio.run(main(p.parse_args()))

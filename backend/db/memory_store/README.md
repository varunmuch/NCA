# Vector store: per-student memory and shared knowledge (pgvector)

Every student gets their own memory: their conversation turns, conversation summaries and
confirmed facts, embedded and searchable, with history. A second, shared table holds public
knowledge (careers, colleges, scholarships). Both are searched the same way (hybrid RAG).

| Table | Scope | Holds |
| --- | --- | --- |
| `memory_chunks` | one student only (RLS) | turns, summaries, confirmed facts; vector + full-text; history via `status` |
| `memory_settings` | one student | pause memory, retention days |
| `memory_events` | one student | audit of created, embedded, superseded, forgotten, expired, exported. Never text |
| `memory_retrievals` | one student | which chunks fed which answer, and which were used. Never text |
| `knowledge_chunks` | shared, read-only to the app | public-source facts with source, URL and `as_of`; the only table with an HNSW index |

Functions: `search_memory(...)`, `search_knowledge(...)`, `sweep_expired_memory()`.
Python: `backend/app/memory/store.py` (and `embedding.py`, the embedder interface).

## Design decisions, and why

**Raw history stays where it is.** `messages`, `conversations` and `student_facts` remain the source of truth.
`memory_chunks` is derived and can be rebuilt from them. "History" is therefore two things: the full chat
(untouched) and the memory's own versions: an old summary or an old fact value becomes `status = 'superseded'`,
kept and browsable but never retrieved. "Forget" deletes the chunk for real and logs an event without text.

**Isolation has two walls.** Every query and every function names the student. On top of that, row-level security
(`app.student_id`, set per transaction by `student_scope`) makes the database itself refuse other students' rows.
RLS only works when the app connects as a normal role: superusers and table owners skip it. `roles.sql` creates
that role and grants it read and write on the app's tables (students, messages, ...) and memory, read-only on
`knowledge_chunks`, and nothing on `alembic_version`. The tests prove the difference (see Verification).

**No approximate index on `memory_chunks`.** One student has hundreds to a few thousand chunks, so an exact scan of
that student's rows through the `(student_id, occurred_at)` index is fast (below) and has perfect recall. An HNSW
index over all students is worse for this access pattern: it finds candidates first and filters by student after,
so a search for one student returned fewer than 6 rows in 40 of 40 trials at default settings. The planner also
chooses the HNSW index by default once it exists, so adding one later would shrink results silently.
HNSW is used where it fits: `knowledge_chunks`, which is shared and large.

**Hybrid retrieval.** Vector similarity and full-text search each produce a ranked list; reciprocal rank fusion
(constant 60) merges them. Recency (half-life 60 days) and importance adjust the score; pinned chunks get a boost.
These weights are starting values to tune against retrieval evals, not conclusions.

**Embedding model guard.** Every chunk records `embedding_model`, and search takes the current model as a required
argument. Vectors from different models are not comparable, so a row embedded by any other model is ignored by the
vector side (and still found by keywords) until the worker re-embeds it. To change models with the same dimension:
set `embedding = NULL, embedding_model = NULL` on the old rows; the worker refills them. A different dimension needs
a new column and a new migration.

**Embedding happens off the chat path.** Insert the chunk with `embedding = NULL`, then fill it in a background job
(`pending_embeddings` / `set_embedding`). Until then it is found by keywords. If the embedder is down, pass no query
vector and search falls back to text. The worker runs one student per job inside `student_scope`, so it never needs a
privileged database role.

**Idempotent indexing.** `content_hash` covers source type, source ids and text; a unique index on
`(student_id, source_type, content_hash)` for active rows means a retried job cannot create duplicates.

**What gets indexed.** Turns (a question and its reply, or a short run of messages), the rolling conversation summary
(replaced, with the old one kept as history), and *confirmed* facts only. A fact the AI merely suggested is not
memory yet.

## How a chat turn uses it

```python
# Before the model call: retrieve
async with student_scope(AsyncSessionLocal, student_id) as db:
    qvec = (await embedder.embed([user_message]))[0]          # None if the embedder is down
    memories = await store.search(db, student_id, qvec, user_message, embedder.model,
                                  conversation_id=conv_id, recent_floor_message_id=first_message_of_this_turn)
    knowledge = await store.search_knowledge(db, qvec, user_message, embedder.model, corpora=["careers"])

# After the reply is saved: record, then index off the chat path
async with student_scope(AsyncSessionLocal, student_id) as db:
    await store.record_retrieval(db, student_id, reply_message_id, "memory", memories, used_ids=[...])
    await store.add_turn(db, student_id, conv_id, user_msg_id, reply_msg_id, f"Student: {q}\nCounselor: {a}", now)
# a job then runs pending_embeddings -> embedder.embed -> set_embedding for that student
```

## Run it locally

```bash
python3 harness/dev/dev_db.py up        # Postgres 16 + pgvector in Docker; writes backend/.env.dev with random passwords
python3 harness/dev/dev_db.py migrate   # builds the database as your app does (init_db, stamp 0005, upgrade head), then applies roles.sql
python3 harness/dev/dev_db.py status    # reachable; pgvector 0.8.x; migration 0006_knowledge_memory
python3 harness/dev/dev_db.py pytest backend/tests/integration/test_memory_store.py
python3 harness/dev/dev_db.py bench --students 30 --chunks 2000     # add --skip-hnsw to skip the slow index experiment
```

Behind the scenes `migrate` does what a fresh database needs: your baseline migration `0001` is a no-op, so tables come
from `app.db.init_db`, then `alembic stamp 0005_agent_activity` (not `head`: head is now 0006), then `alembic upgrade head`,
then `db/memory_store/roles.sql`. `roles.sql` is safe to re-run, and must be re-run whenever the tables are recreated
or a migration adds a table, because the grants live on the tables; `migrate` always re-applies it.

No Docker? Use your own local Postgres 16 with pgvector: `CIE_DEV_USE_EXISTING=1 python3 harness/dev/dev_db.py up`, then edit
`backend/.env.dev` to match. The tool only ever touches a localhost database named `cie_dev*`, `cie_test*` or `cie_kit*`.
Set `CIE_EMBEDDING_DIM` before the first `migrate` if you do not want 384.

In production the app's `CIE_DATABASE_URL` must use the `cie_app` role, not the owner. Migrations run as the owner.

## Verification (run here on Postgres 16 with pgvector 0.8.7, not Docker)

- 11 integration tests pass as the restricted `cie_app` role on a database built with the real Alembic path
  (create_all, stamp 0005, upgrade 0006): isolation between students, hybrid search, model guard, idempotent
  indexing, pause, history and supersede, forgetting, recent-turn exclusion, cascade deletes, retention sweep, shared
  knowledge read-only access, retrieval logging.
- The same tests run as a superuser fail the isolation and read-only-knowledge tests, which shows RLS depends on the role.
- Downgrade then upgrade works; `CIE_EMBEDDING_DIM=768` produces a 768-dimension column.
- Your 144 existing tests pass with these files added (the integration tests skip without a database).
- Benchmark, 60,000 synthetic 384-dimension chunks (30 students x 2,000), restricted role:
  `search_memory` p50 about 10 ms and p95 about 12 to 16 ms; about 2.7 KB per chunk including indexes; the plan reads
  that student's rows through the student index and sorts the top results.

## Not verified, and open

- The docker compose file was not run (no Docker here); the same steps were run against a local Postgres install.
- No real embedding model was used. The tests use a hashing stand-in that only matches shared words, so retrieval
  *quality* is untested, and so is HNSW recall on real embeddings. Measure both once a model is chosen.
- Latency was measured one query at a time; concurrent load is untested.
- Open decisions: the embedding model and dimension (default 384; storage and speed scale with it), the chunking
  rule for long turns, how often to refresh summaries, and the recency and importance weights.
- Nothing is wired into `counselor_service.py` yet.

## Privacy policy: staff sharing, hard moments, retention

- **Staff sharing.** `student_sharing.share_facts_with_staff` (migration 0009, default off) lives in its own table, outside the row-level security on `memory_settings`, so the staff view can read it. When on, staff see only confirmed, career-relevant facts (`app/services/sharing.py`): never health, mental health, disability, family situation, religion, sexuality, immigration status, or constraints such as money, transport or caregiving. Staff never see chat messages, summaries or memory.
- **Hard moments.** A crisis or distress turn shows the student no suggested facts and saves none, but it IS indexed into memory with `memory_chunks.sensitive = true`; a summary of a chat that held one is flagged too. Sensitive chunks come back only for that student, go into the untrusted memory block under the note "use for tone and care only; do not bring up unless the student does", and are never given to grounding as recalled text. Forget and forget-all delete them like any chunk. No staff route, count, export or log shows the flag; `memory_events` and logs hold ids and kinds only.
- **Retention.** `retention_days` stays NULL (keep until the student forgets) by default. Students can forget one memory or all of it at any time.
- **OPEN (COPPA, students under 13).** Undecided: either the school sets a retention limit, or the school confirms all students are 13 or older. No under-13 retention code exists yet.

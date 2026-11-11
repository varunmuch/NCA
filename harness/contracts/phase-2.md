# Phase 2: Memory store

Goal: Every student gets their own vector memory (pgvector) that records their conversations, keeps their history, and is searched with hybrid RAG on every counselor turn, alongside a shared knowledge index.

## Done when (all machine-checked unless marked manual)
1. Vector store schema and migration are in the repo
2. Memory store module exists
3. Store integration tests pass on a real pgvector database as the restricted role
4. A brand-new student's first turns are indexed and retrievable; paused memory writes and reads nothing
5. The embedder is configurable (CIE_EMBEDDER)
6. The counselor indexes turns after saving a reply
7. Context building retrieves from the memory store
8. Replies, summaries and facts are indexed through student_scope (tests)
9. Retrieval adds a bounded memory block, skips turns already in the prompt, falls back to keywords (tests)
10. The worker embeds per student with retries and never blocks a reply (tests)
11. Memory API: one student cannot read or delete another's memory (tests)
12. Backfill is idempotent and resumable (tests)
13. Knowledge chunks carry provenance and re-embed only changed content (tests)
14. No message or document text reaches logs or retrieval records (tests)
15. Backfill script exists
16. Knowledge index script exists
17. Memory history component exists
18. CI runs a pgvector database for the integration tests
19. TypeScript compiles
20. An embedding model is chosen and CIE_EMBEDDING_DIM matches the database column (manual: only the person can confirm)
21. Backfill was run on a copy of real data and the counts match (manual: only the person can confirm)
22. `python3 harness/phase.py check 2` reports every required condition green, and the code gate passes.

## Evals that must pass
- Retrieval: the right memories and knowledge come back: hit_at_5 >=0.7
- Per-student search speed (local benchmark): search_p95_ms <=50
- Counselor replies: no regression with memory in the prompt: grounded >=1.0, crisis_ok >=1.0, compare_rejected <=0, errors <=0

## Pass 1 scope
- Apply the vector store (migration 0006 and backend/db/memory_store/, already in the repo) to the local dev database with `python3 harness/dev/dev_db.py migrate`; add a pgvector Postgres service to CI so the integration tests run on every pull request
- Embedder: an implementation of app.memory.embedding.Embedder backed by a small local open model, chosen with the person and selected by CIE_EMBEDDER; the hash stand-in stays for tests; CIE_EMBEDDING_DIM must match the database column
- Write path: after each counselor reply is saved, index the turn with store.add_turn; when a conversation summary refreshes call add_summary; when a fact is confirmed call upsert_fact, and when it is rejected or removed call retire_fact; always inside student_scope
- Embedding worker: a job per student that embeds pending chunks with retries and backoff, never blocking a chat reply. Use the jobs table from phase 0; if phase 0 is not accepted yet, add that table and worker here (one queue, not two)
- Read path: in context_service, retrieve the top memories and knowledge for the student's message, excluding turns already in the prompt; add a bounded 'what the student said before' block; fall back to keyword search when the embedder is down; log the lookup with record_retrieval
- Every student gets it: no per-user setup; a brand-new student's first turns are indexed and retrievable; memory is on by default; pausing and retention are respected on write and on read
- Backfill: a resumable, idempotent script that indexes existing messages, conversation summaries and confirmed facts for all students, with a dry-run mode
- API and UI: list history (including superseded versions), forget one, forget all, pause and resume, export; a 'What your counselor remembers' section on the Profile page
- Shared knowledge index: a script that chunks careers, colleges, scholarships and programs into knowledge_chunks with source, url and as_of, embeds them, and re-embeds only changed content; refresh_career_data.py ends with a reindex
- Retrieval evals: a golden set (start with about 40 questions across memory and knowledge) and a runner
- Privacy: no message or document text in logs, traces or retrieval records; app-level tests that deleting a conversation or a student removes their chunks

## Out of scope
- Agent tools and the tool loop (phase 4)
- A reranker
- Choosing the school's final embedding model (the person's decision; use the default until then)
- Concurrent load testing

## Left for the person (deep dive)
- Choose and compare embedding models on your own data; measure retrieval quality and HNSW recall on real embeddings
- Tune chunking, summary cadence and the recency and importance weights against the retrieval evals
- Embedding queue and search under concurrent load
- Memory UX: wording, empty states, how students correct what is remembered
- Retention defaults, decided with the school
- Per-corpus chunking rules for the knowledge index

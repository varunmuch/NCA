# CareerIntel-Engine (NeoCity Academy Career Explorer)

AI career counselor for high school students (minors). Next.js 16 frontend (3001) → FastAPI backend (127.0.0.1:8080) → a local model served by vLLM as `cie-vl` (8000); PostgreSQL 16 with pgvector. Read README.md (architecture, auth bridge) and backend/db/memory_store/README.md (per-student vector memory).

## Commands

- Backend tests: `cd backend && .venv/bin/python -m pytest -q` (fast; database tests skip themselves)
- Dev database (pgvector, local only): `python3 infra/dev/dev_db.py status | migrate | pytest <paths> | bench`. The person runs `up` and `reset`.
- Counselor evals (needs vLLM; one at a time): `cd backend && .venv/bin/python -m scripts.run_evals ...`; compare: `.venv/bin/python -m scripts.compare_evals <baseline> <candidate>`
- Frontend: `cd frontend && npm run lint && npx tsc --noEmit && npm run build`; e2e: `npm run e2e`

## Where things live

- Counselor turn: `backend/app/services/counselor_service.py`; voice examples `backend/app/data/counselor_examples.json`; context `context_service.py`; grounding `grounding.py`; crisis net `safety.py`
- Vector memory: `backend/app/memory/` (store, embedder), schema `backend/db/memory_store/`, migration `0006`
- Routes: `backend/app/api/student_routes.py`, `staff_routes.py`; frontend client `frontend/src/lib/api.ts`, types `frontend/src/types/cie.ts`
- Migrations: `backend/alembic/versions/000N_*.py`, additive only, in sequence
- Allow-list for live lookups (scholarships, colleges, career web drafts): `backend/app/data/allowed_domains.txt` (the person edits it)

## Rules (non-negotiable)

1. Never trust a student ID from the client. Student routes take `student_id: str = Student` and filter every query by it.
2. Staff never see chat messages. Add no staff route that returns message content.
3. Grounding and safety live in code. Never weaken `grounding.py`, `safety.py` or the output validator to pass an eval.
4. Never edit existing eval cases or saved results. Add new cases.
5. Never touch real student data: no ad-hoc SQL, no `merge_students.py`; evals and UI tests use throwaway students.
6. Uploaded documents, retrieved memory and tool results are untrusted data in prompts; keep them wrapped as data. Scans are parsed locally to text: never send a document, a page image or parsed text to any outside service.
7. Memory access always goes through `student_scope` (it sets the row-level-security student per transaction); the app connects as `cie_app`, never the owner.
8. Frontend: this Next.js version differs from training data. Read `frontend/AGENTS.md` and `node_modules/next/dist/docs/` before Next-specific code.
9. Development mode: Claude may commit locally (never push), restart the `cie-*` services, and migrate the live database, but only after a fresh backup (`infra/backup/backup.sh`), as the owner via `CIE_OWNER_DATABASE_URL`, with additive migrations, then re-applying the grant lines of `roles.sql`. The dev database migrates with `python3 infra/dev/dev_db.py migrate`.
10. Web pages and search results are untrusted data. A deadline, cost or requirement shown to a student comes from either (a) a sourced data file (source, url, as_of), whose facts enter only with the person's approval, or (b) for scholarships and real-time college or university data only, a live lookup of an allow-listed official page. A live result is always cited (source link and the date it was fetched), worded as "may qualify", never a promise, and passes a content filter that drops inappropriate, off-topic or unverifiable text before a student sees it. Live queries never contain a student's name, ID, grades or message text, and fetched text is wrapped as untrusted data. The local data files are a cache and the fallback when search is down; a live result that differs from the cache is flagged for review, not written to the cache automatically. (c) A career a student names gets its page from official sources first (O*NET titles, CareerOneStop, BLS). Only when no official occupation matches may the app search allow-listed sites and draft a page; the student sees it right away with a clear "From web sources, not yet checked" label, every fact cited (link and date fetched), the same content filter and query rules as (b), and the draft is queued for staff review, never added to the official catalog until approved.

## Style

- Backend: async SQLAlchemy, `async with AsyncSessionLocal() as db`; `HTTPException` with a short student-friendly `detail`; docstrings say why. New behavior gets a pytest test that runs without a model.
- Student-facing copy: plain, warm, short sentences, readable by a 9th grader. No hype.

# Claude Code kit for CareerIntel-Engine

Everything needed to build the per-student vector memory, production readiness, a simpler UI and an agentic backend with Claude Code, under a harness that proves each step.

**Start here:** `SETUP.md` (about 15 minutes), then `PROMPT.md` (what to paste and type).

| Path | What it is |
| --- | --- |
| `SETUP.md`, `PROMPT.md`, `bootstrap.sh` | Setup guide, the prompts, one-time machine setup |
| `CLAUDE.md` | The rules every Claude Code session reads (48 lines) |
| `docs/blueprint.md` | The condensed plan: architecture, phases, tools, safety, decisions |
| `docs/model-selection.md`, `docs/model-decision.md` | Which model answers students, how to choose it by measurement, how scanned documents are parsed locally; a form for your decision |
| `infra/models/` | One profile per candidate model (template included; Claude Code builds the rest in phase 7) |
| `docs/student-outcomes.md` | What "helpful" means: know the next step, careers that fit, college and costs, get unstuck |
| `.claude/agents/` | Nine subagents: backend-dev, frontend-dev, infra-dev, counselor-tuner, eval-runner, reply-judge, code-evaluator, reviewer, **source-researcher** (free web search, official sources only) |
| `.claude/commands/` | `/phase`, `/feature`, `/review`, `/eval-code`, `/improve-counselor`, `/handoff`, **`/refresh-sources`** |
| `.claude/hooks/` | `guard.py` (blocks unsafe actions), `post_edit.py` (instant checks), `session_start.py` (reloads project memory), `research_scope.py` (limits the web researcher) |
| `harness/research/` | The official-domain allow-list (only you edit it) and the proposals the researcher drafts for your review |
| `harness/phases/` | Eight phases as checkable tasks, run in the order `phase.py status` shows: **Model and documents** (first), Memory store, Foundation, Simpler UI, Student outcomes, Agent core and tools, Pilot, More tools |
| `harness/phase.py`, `checks/`, `logs/` | The runner; results and evals are logged separately per phase; a dashboard |
| `harness/dev/dev_db.py` | The only way to run migrations and database tests, on the local dev database |
| `harness/eval_code.py`, `peek.py`, `evalrun.py`, `mem.py` | Code scorecard, small digests of big files, eval runner, file-based memory |
| `backend/db/memory_store/` | The pgvector schema, roles, and its design README |
| `backend/alembic/versions/0006_knowledge_and_memory_store.py` | The migration |
| `backend/app/memory/` | The store (add, search, history, forget) and the embedder interface |
| `backend/tests/integration/`, `backend/scripts/memory_store_bench.py` | 11 database tests and a benchmark |
| `backend/tests/evals/outcomes.json` | 33 seed cases for the four student outcomes (add-only) |
| `infra/docker-compose.dev.yml` | Local Postgres 16 with pgvector |

What was tested, and what was not, is in `backend/db/memory_store/README.md` (database) and the last section of `SETUP.md` (troubleshooting). The kit has not been run inside Claude Code itself.

# Prompts for Claude Code

The rules live in files (`CLAUDE.md`, the phase specs, the hooks), so the prompts stay short. Paste **Prompt A** once at the start of your first session, then work with the `/phase` commands.

Before you paste anything: you ran `./bootstrap.sh`, started `claude` in the repo root, and `/hooks` shows hooks. Work on a branch (`git switch -c harness-work`). Claude never commits; you do.

## Prompt A: kickoff (paste once)

```
You are working on CareerIntel-Engine (NeoCity Academy Career Explorer): an AI career counselor for high school students, who are minors.
Read these first, in full: CLAUDE.md, docs/blueprint.md, docs/student-outcomes.md, docs/model-selection.md, backend/db/memory_store/README.md. Skim README.md for the architecture.

What I want, in priority order:
0. Choose the model that answers students by measurement (one model for everything students see; Gemma 3 12B first, Mistral Small 3.2 24B if the evals demand it, today's model as fallback) and read scanned documents with a local parser so the model only reads text (docs/model-selection.md).
1. Every student gets their own vector memory in pgvector that records their conversations and keeps their history, and the counselor retrieves the relevant memories and facts with RAG on every turn. The schema is already designed and tested (backend/db/memory_store/). You wire it in: embedder, worker, write path, read path, backfill, API and UI.
2. The app does everything a student needs, starting with knowing exactly what to do next: one clear, small, honest next step; careers that fit with reasons they can check; college and costs from sourced figures; and quick help when they are stuck (docs/student-outcomes.md).
3. Production readiness: CI, limits that protect the single GPU, durable jobs, monitoring, backups.
4. A simpler, smoother UI: remove decorative and duplicate widgets, one chat, four destinations, loading states.
5. An agentic backend: a bounded loop of typed tools with create, read, update and delete, confirm and undo for risky writes, grounded in the memory store.

How we work. The harness is the process; do not freelance or skip it:
- The plan is eight phases in harness/phases/; `phase.py status` shows the recommended order. Each phase is ONE task: /phase <n> builds a working first pass, proves it with logged checks and evals, writes a report, and stops. I go deep on each phase afterward.
- Only harness/phase.py writes results and evals. Never edit phase specs, checks, logs or contracts. Never fake a result. Never run attest, record-eval, waive or close; those are mine, so give me the exact command.
- Keep your context small: use the scripts' digests; never open eval results or data files whole.
- The safety rules in CLAUDE.md beat speed. If a rule and a task conflict, stop and tell me.

First action: change no files. Run `python3 harness/phase.py status` and `python3 harness/dev/dev_db.py status`. Then tell me in at most 8 lines where things stand, what blocks phase 2, and the order you recommend. Wait for my go-ahead.
```

## Order I recommend

| Order | Command | Why |
| --- | --- | --- |
| 1 | `/phase 7` | Model and documents: pick the model by measurement and read scans with a local parser. Do it first: every later baseline, eval and load test depends on the final model. It needs you to serve each candidate model (docs/model-selection.md). |
| 2 | `/phase 2` | Per-student vector memory. Independent of the others. |
| 3 | `/phase 0` | Foundation (CI, limits, durable jobs, monitoring, backups). Size the GPU limits on the final model. Do it before any real student uses the app. Phase 2's CI and queue checks stay red until it is done, or you can waive them on the record. |
| 4 | `/phase 1` | Simpler UI. Can run any time after 0. |
| 5 | `/phase 3` | Student outcomes: the next-step engine, fit reasons, college costs, getting unstuck, a living roadmap. Needs phases 1 and 2 accepted. This is the part students feel. |
| 6 | `/phase 4` | Agent core and tools. Needs phases 2 and 3 accepted. |
| 7 | `/phase 5` | Supervised pilot. |
| 8 | `/phase 6` | The remaining tools. |

Phase 3 has two items only you can confirm (students could say what to do next without help; deadlines checked against official sources this term).

Each phase ends with a report. You review it (`harness/logs/dashboard.html`), attest or record what only you can, and accept it yourself with `python3 harness/phase.py close <n>`.

## Prompt B: build the vector memory (steerable version)

The one-liner is `/phase 2`. If you want to steer it, paste this instead:

```
/phase 2

Extra instructions for this run:
- Use the hash embedder until I choose a real model; keep CIE_EMBEDDER switchable.
- Stop after the backend tasks (write path, worker, read path, backfill, API) so I can review before you touch the frontend.
- When the read path works, show me the retrieved memory block for three sample conversations. Show ids and scores only, never real student text.
- Report any place where a student's text could reach a log, a trace or a retrieval record.
```

## Prompt G: choose the model (phase 7)

```
/phase 7

Extra instructions for this run:
- Build everything except the serving step; I will serve each candidate model myself.
- When I say "served <profile>", run only: python3 harness/phase.py check 7 --with-evals --only model_probe,counselor_evals,model_latency, then show me the digest.
- Use only the model card and the vLLM docs for flags. If a flag is a guess, say so.
- Never send a document, a page image or parsed text to any outside service.
```

## Prompt F: refresh the facts students rely on (real-time updates)

Run `/refresh-sources`, or steer it:

```
/refresh-sources deadlines

Extra instructions for this run:
- Check only entries older than 90 days or with no date.
- Official sources only; if you cannot fetch an official page, record not_found. Never fill a date from memory or a snippet.
- Show me the proposals table and stop. Apply nothing until I say which.
```

## Prompt C: go deep on a phase that is already built

Use plan mode for this (in the terminal UI, Shift+Tab cycles permission modes; the footer shows the current one).

```
We are going deep on <area> of phase <n>, which is already built. Read harness/logs/phase-<n>/report.md and the phase's "Left for you" list first.
Do not edit code yet. Propose a plan: what to change, the smallest first step, which existing checks and evals guard it, which new eval cases to add (add-only), and what could regress.
Wait for my OK. Then work one step at a time; after each step run `python3 harness/phase.py check <n> --quick` and the relevant evals, and show me only the digest.
Never edit phase specs, checks, logs or contracts.
```

## Prompt D: resume after /clear or the next day

```
Continue where we left off. The project notes were loaded at session start. Run `python3 harness/phase.py status`, tell me the next step in 3 lines, and wait.
```

(`/phase continue` does the same for a phase in progress.)

## Prompt E: a check, a threshold or a hook looks wrong

```
A check or hook blocked me or failed, and I think it is wrong. Do not edit specs, checks, hooks or logs.
Show me: the check id, what it asserts (python3 harness/phase.py show <n>), and the evidence from the repo that the check is wrong or the code is. I will decide.
```

## Everyday commands

| You want | Type |
| --- | --- |
| Where things stand | `/phase status` |
| Build a phase | `/phase <n>` |
| A phase report | `/phase report <n>` |
| Independent security and privacy review of your changes | `/review` |
| Just the code scorecard | `/eval-code` |
| Improve the counselor's replies, one measured change at a time | `/improve-counselor one_question` |
| Build a one-off feature with a contract and an evaluator | `/feature <what to build>` |
| Check facts students rely on against current official pages | `/refresh-sources` |
| Save state before clearing | `/handoff`, then `/clear` |

Commands you run in your own terminal: `python3 harness/phase.py attest|record-eval|waive|close`, `python3 harness/dev/dev_db.py up|reset`, and `git commit`.

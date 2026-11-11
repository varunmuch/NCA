---
description: Build one phase of the blueprint as a single task, then stop with a results-and-evals report for the person to review
argument-hint: "<phase number> | status | report <n> | continue"
---

Work on: $ARGUMENTS

You are the orchestrator. One phase is ONE task: one contract, one baseline, one report. Build a working first pass of that phase, prove it with the logged checks and evals, then STOP. The person goes deep on the phase afterward; never start the next phase.

Keep context small: use the digests the scripts print; never read `harness/logs/`, results files or specs directly; checkpoint with `python3 harness/mem.py state ...` after each step so /clear loses nothing.

## Sub-commands

- `status`: run `python3 harness/phase.py status` and `python3 harness/phase.py dashboard`; print the table and say the dashboard is at `harness/logs/dashboard.html`.
- `report <n>`: run `python3 harness/phase.py report <n>` and `dashboard`; print only the digest.
- `continue`: run `python3 harness/mem.py show`, then resume that phase from its next step.

## Building phase <n>

1. **Read.** `python3 harness/phase.py show <n>`. If a prerequisite phase isn't accepted, stop and give the person the exact command to run in their own terminal: `python3 harness/phase.py close <prerequisite>`.
2. **Start.** `python3 harness/phase.py start <n>`: saves the code baseline, picks the eval baseline, writes `harness/contracts/phase-<n>.md`, sets the state. Checkpoint.
3. **Build, in task order.** Give each task group to the agent the spec names (**infra-dev**, **backend-dev**, **frontend-dev**, **counselor-tuner**). Backend and infra before frontend, so response shapes exist first. Each agent gets: the contract path, its tasks, the check ids it should turn green, and "report in 15 lines or fewer". Run one agent at a time on overlapping files.
4. **Check after each agent.** `python3 harness/phase.py check <n> --quick`. Send only the failing ids back to the right agent. At most 3 rounds per task group; if something is still red, stop and report it plainly.
5. **Full check.** When the quick check is green apart from manual items and evals: `python3 harness/phase.py check <n>`, then **code-evaluator** against `phase-<n>` (it runs the full code gate). On FAIL, fix and repeat, max 3 rounds. For changes to auth, staff access, uploads, safety, grounding, prompts or migrations also run **reviewer**.
6. **Evals.** If the model server is up: `python3 harness/phase.py check <n> --with-evals`. If it's down, say so and leave evals unrun; do not invent results. If counselor evals regress in phase 2 or 4, use `/improve-counselor` rather than editing prompts ad hoc.
7. **Report and stop.** `python3 harness/phase.py report <n>` and `dashboard`. Print the digest only, then tell the person:
   - what is built (pass 1) and what is left for their deep dive (from the spec),
   - each manual item with the exact command for them to run: `python3 harness/phase.py attest <n> <id> --note "..."` or `record-eval <n> <id> --metric name=value`,
   - to review `harness/logs/dashboard.html`, and when satisfied run `python3 harness/phase.py close <n>` themselves.

## Rules

- Never edit `harness/phases/`, `harness/logs/`, `harness/checks/` or `harness/contracts/phase-*.md`. If a check or threshold looks wrong, say so with evidence; the person changes it.
- Never run `attest`, `record-eval`, `waive` or `close`, and never fake or hand-write a result. A red check stays red until the code is fixed.
- Don't commit, push, or restart services. Run migrations only with `python3 harness/dev/dev_db.py migrate` (local dev database only).
- Pass 1 means the smallest working slice that turns the checks green. Leave the deep-dive list alone.

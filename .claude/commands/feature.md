---
description: Build a feature with a written contract, the dev subagents, and an independent evaluator gate
argument-hint: "<what to build>"
---

Build this feature for CareerIntel-Engine: $ARGUMENTS

You are the orchestrator. Plan and decide; delegate the work. Don't commit, push, or restart services. Run migrations only with `python3 harness/dev/dev_db.py migrate` (local dev database only).

Keep context small: subagents return short reports, so don't ask for more; never read eval results files whole (`python3 harness/peek.py ...`); and checkpoint to files at each numbered step with `python3 harness/mem.py state task="..." contract=<name> stage=<plan|build|evaluate|fix> next="..." baseline_code=base-$SHA`, so a /clear or compaction loses nothing. If I say `continue`, run `python3 harness/mem.py show` and resume.

1. **Baseline.** `SHA=$(git rev-parse --short HEAD)`. If `harness/scores/base-$SHA.json` doesn't exist and the tree is clean, run `python3 harness/eval_code.py --save base-$SHA`.
2. **Understand.** Use the built-in Explore agent to find the code this touches and the closest existing feature to copy.
3. **Contract (before any code).** Only **contract-auditor** writes or changes contracts. Give it the person's feature request in their own words and have it create `harness/contracts/<short-name>.md` (never write or edit a contract yourself):
   - Goal in one sentence.
   - Done-conditions: 3–8 checkable statements ("GET /api/v1/x returns only the signed-in student's rows; a test proves student A can't read B's"). Each must be verifiable by a test, a command, or reading specific code.
   - Out of scope.
   - API shape (request/response) if any.
   Show me the contract and wait for my OK if the feature touches staff access, chat visibility, safety behavior, uploads, or the database schema. Otherwise continue.
4. **Generate.** **backend-dev** first (give it the contract), then **frontend-dev** with the exact response shapes backend-dev reported. If the dev agents' tests don't cover every done-condition, send the gap back to them.
5. **Evaluate.** Give **code-evaluator** the contract name and baseline label. On `FAIL`, pass its numbered list to the right dev agent and evaluate again. At most 3 rounds; after that, stop and report what's still failing. Never edit the contract to make a FAIL pass; if a condition was wrong, tell me. Only after a PASS from the full gate on the current code, run `python3 harness/mem.py state stage=done` (it refuses otherwise), then `python3 harness/mem.py decide "<any design choice worth remembering and why>"`.
6. **Model-facing changes.** If the counselor's prompt, context, or replies changed, also run the counselor evals (eval-runner, then `scripts.compare_evals`).
7. **Safety review.** If the diff touches auth, staff routes, uploads, grounding, safety, prompts, or migrations, have **reviewer** look at it too.
8. **Report.** What was built, the evaluator's final verdict and conditions table, migration command if any, and what I need to do.

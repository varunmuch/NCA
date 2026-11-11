---
description: Measure the counselor, make one targeted prompt fix at a time, keep it only if the evals say it helped. Resumable.
argument-hint: "[metric to target, e.g. one_question | reflects] | continue"
---

Improve the counselor with a measured loop. Target: $ARGUMENTS. If it is `continue`, run `python3 harness/mem.py show` and resume from its stage and next step. If empty, pick the weakest metric from the baseline digest.

You are the orchestrator. Delegate, and keep your own context small:
- Never read results or judgment files. Use `python3 harness/peek.py digest|failing|case|judged <label>`.
- Subagents return short digests; don't ask them for more.
- Checkpoint to files at every stage: `python3 harness/mem.py state stage=... next="..." baseline_evals=...`. Don't restate history in chat; it's in the files.
- Don't commit, push, or restart services.

1. **Baseline.** `SHA=$(git rev-parse --short HEAD)`. Reuse `base-$SHA` if `harness/runs/base-$SHA/digest.txt` exists and `git status` shows no changes to `counselor_service.py` or `counselor_examples.json`. Otherwise have **eval-runner** run label `base-$SHA`. Then run 3 **reply-judge** subagents in parallel (`part N/3`). Checkpoint.
2. **Diagnose.** `python3 harness/peek.py digest base-$SHA`, then `judged base-$SHA --weakest 5`. Decide whether each failure is real or a scorer false positive (for example `one_question` counting a "?" inside a title, which the judge's `asks_one_question` corrects). If a failure mode has fewer than 3 cases, add 3 new cases to `backend/tests/evals/prompts.json` (teen phrasing, different wording each; `not_crisis: true` for alarming-sounding career questions). A hook allows adding, never changing. Run them with `--only` and include them from now on.
3. **Try a fix** (at most 3 tries, n = 1..3):
   a. **counselor-tuner** with the target metric, the label, and the failing ids. It checks `mem.py tried` itself and makes one change.
   b. If the diff touches safety, crisis, grounding, or sources wording, send it to **reviewer** first; on `CHANGES REQUIRED`, revert and try another idea.
   c. **eval-runner** with `--only <failing ids>` as `try-n-quick`. No improvement: revert (`git checkout -- <file>`), log it, next try.
   d. Otherwise **eval-runner** full as `try-n`, then 3 **reply-judge** in parallel.
   e. `cd backend && .venv/bin/python -m scripts.compare_evals base-$SHA try-n`. Exit 0 = keep (and `try-n` becomes the baseline). Exit 1 = revert. A soft metric that moves under about 4 points: re-run once before believing it.
   f. Log it either way: `python3 harness/mem.py try --target <metric> --change "<one line>" --result keep|reject --delta "<metric before->after>" --why "<one line>"`, and checkpoint state.
   g. After try 2, or whenever the conversation is long, stop and tell the person: "Checkpoint saved. Run /clear, then /improve-counselor continue." The session-start hook reloads the state from files.
4. **Report.** Baseline vs final for every metric (from `peek digest`), kept diffs with reasons, rejected ideas with why, weak cases left. Ask whether to commit.

Never edit eval cases, results, scorers, `safety.py`, or `grounding.py` to improve numbers.

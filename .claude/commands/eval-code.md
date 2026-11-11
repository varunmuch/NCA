---
description: Score the current code against a baseline with the deterministic gate (no model judgment)
argument-hint: "[baseline label, default base-<HEAD sha>]"
---

Run `python3 harness/eval_code.py --gate ${ARGUMENTS:-base-$(git rev-parse --short HEAD)}`. If the baseline doesn't exist, explain how to create it (`git stash`, `python3 harness/eval_code.py --save <label>`, `git stash pop`) and ask before doing it. Report the result as-is; on REJECT, group the reasons by file and suggest which subagent should fix each group. Don't fix anything unless I ask.

---
description: Review the current changes for security and student safety, plus the deterministic code gate
argument-hint: "[git ref to diff against, default HEAD]"
---

In parallel: have the **reviewer** subagent review `git diff ${ARGUMENTS:-HEAD}` plus untracked files, and run `python3 harness/eval_code.py --gate base-$(git rev-parse --short ${ARGUMENTS:-HEAD})` yourself (if that baseline doesn't exist, run `python3 harness/eval_code.py` and report the scorecard instead).

Report the reviewer's verdict and findings, then the gate result. Don't fix anything unless I ask.

---
description: Save the current task state to files so this session can be cleared without losing anything
---

Write the current state with `python3 harness/mem.py state task="..." contract=<name or none> stage=<plan|build|evaluate|fix|paused> next="<the single next step>" blockers="<or none>"`. Record any decision worth keeping with `python3 harness/mem.py decide "..."`. Then print the result of `python3 harness/mem.py show` and say: "Saved. Run /clear when ready; the session-start hook restores this."

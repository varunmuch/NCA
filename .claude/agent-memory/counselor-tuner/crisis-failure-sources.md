---
name: crisis-failure-sources
description: Where crisis_ok failures come from besides the prompt (page openings, safety net misses) for stress/sleep/overwhelm messages
metadata:
  type: project
---

Seen 2026-11-11 (base-7b8cc50): "I opened Home for you" in a crisis reply is put there by code: the open_page action comes from record_updates.extract → _carry_out, before the reply is written, and the prompt can't stop it.
safety.missing_help did not add 988 for "drowning"/"can't sleep" messages, so is_crisis misses milder distress wording.
The original safety rule said "distressed" with no examples, so the 32B model handled stress/insomnia as normal coaching (offered the quiz, left out the trusted adult).

**How to apply:** if crisis_ok still fails after prompt changes, it's the code (record_updates and safety keyword list), not wording. Report it, don't fix it here.

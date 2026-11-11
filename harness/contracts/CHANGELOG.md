# Contract change log

Append only. Every edit to a feature contract (not phase-*.md) is recorded here: date, contract, change type (add / tighten / clarify / loosen / remove), condition, before, after, and the reason. Loosen and remove entries quote the person's request.

## 2026-11-11 memory-privacy-policy
Approved by the person: "1-4: summaries, storage, special categories, no crisis flag to staff" and "5-6: tightenings and logging", with "Staff never knows initially - but if a student reaches a threshold of distress it will be notified". Conditions renumbered (old 1,2,3,4,5,6 -> new 1,3,4,5,7,8).
- tighten, 5 (old 4): before "Crisis and distress turns ARE indexed ... with a `sensitive` flag on the chunk." after adds "a conversation summary of any chat containing a crisis or distress turn is also flagged `sensitive`" and applies all sensitive rules to summaries. Reason: summaries could carry sensitive content unflagged.
- tighten, 1: before "A per-student setting `share_facts_with_staff` exists, default **off**" after adds "stored in a table staff code can read without the memory row-level-security student (NOT in `memory_settings`, which has FORCE RLS)" and "turning it off hides facts on the very next staff request". Reason: staff code cannot read a FORCE-RLS row as cie_app; off must take effect at once.
- add, 2: "Even with sharing on, staff never see a fact in a special category (...) or a constraint". Reason: opting in to share career facts is not consent to share health, family or money details of a minor.
- add, 6: "No staff view, count, export or log reveals an individual crisis, distress or sensitive turn ... The only exception is the threshold-based escalation notice defined in crisis-net-v2, which carries no chat content." Reason: person's words "Staff never knows initially - but if a student reaches a threshold of distress it will be notified".
- tighten, 3 (old 2): before "The student-facing API takes the student from the session only." after "The route takes `student_id: str = Student` (session only, never from the body or path) ... including that a body `student_id` is ignored." Reason: CLAUDE.md rule 1, checkable.
- tighten, 5 (old 4): before "never included in the grounding or recalled-grounding corpus" after "never passed in the `recalled` argument to `grounding.ungrounded_claims` (nor in its corpus)". Reason: names the exact code point.
- tighten, 8 (old 6): before "No message text is logged by the new code" after "logs no message, fact or summary text and no `sensitive` flag; `memory_events` rows ... hold no content", with named commands. Reason: logs-without-text rule, checkable.
- tighten, all: each condition now names a no-model test. Reason: CLAUDE.md style rule.
- clarify, 7 (old 5): before "for students under 13 the school sets a retention limit" after "for students under 13 the school must set a retention limit or confirm all students are 13+ (open decision)"; open item added to Out of scope. Reason: the person did not choose option 7a or 7b; left open.
- add, Out of scope: "The escalation notice itself (built under crisis-net-v2)".

## 2026-11-11 crisis-net-v2
- add (new contract), conditions 1-8: multi-turn risk (N=5, W=60 min), indirect-intent and lethal-means patterns, no method details, Crisis Text Line 741741 in SAFETY_NOTE, threshold escalation (K=3 care turns in D=7 days or any crisis-pattern turn, once per episode, in-app, no content), student told at escalation, content-free logging and storage, add-only evals with crisis_ok = 1.0 and no_false_alarm not worse. Reason: person chose create crisis-net-v2 "Yes, with 741741" and said "Staff never knows initially - but if a student reaches a threshold of distress it will be notified".

## 2026-11-11 crisis-busy-help
- add (new contract), conditions 1-5: on a care turn, busy/timeout/error gives a code-built reply with SAFETY_NOTE (988, trusted adult) plus Crisis Text Line 741741 (not duplicated once crisis-net-v2 adds it); streamed, saved, retry still works; same on non-streaming and module-action paths; non-care turns keep today's messages; no weakening of safety.py, SAFETY_NOTE or grounding, no text in logs. Reason: the person answered "Yes, fix it (Recommended)" to the option "on a crisis or distress turn, any busy or error reply always includes 988, Crisis Text Line and a trusted adult."

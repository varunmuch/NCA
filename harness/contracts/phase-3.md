# Phase 3: Student outcomes

Goal: A student leaves knowing exactly what to do next, can find careers that fit with reasons they can check, can plan college and costs from sourced figures, and gets unstuck quickly when confused. The helpful part of the app, built on the memory from phase 2. The roadmap is a living path: it shows where the student is, stays current through sourced, reviewed updates, and never changes under their feet without saying so.

## Done when (all machine-checked unless marked manual)
1. Next Step engine exists
2. Home uses the engine, not the fixed ladder
3. Next-step API routes exist
4. next_step_events migration exists
5. Engine: one primary step, urgency ordering, effort, stable output, no repeat after dismiss (tests)
6. Next-step API: one student cannot act on another's step; snooze and dismiss work (tests)
7. Counselor replies end with a next step or one question, and agree with Home (tests)
8. Every fit reason points to something the student gave (tests)
9. Cost figures trace to a data row and 'may qualify' is never a promise (tests)
10. Stuck detector and reply shape; crisis path still wins (tests)
11. Glossary terms are found and defined from sourced entries (tests)
12. Every deadline has a source, url and as_of
13. Every glossary term has a source and as_of
14. Next Step card component exists
15. Fit reasons component exists
16. Cost comparison component exists
17. Term hint component exists
18. Outcome eval runner exists
19. 'You are here' is right, and a refresh keeps checked-off steps (tests)
20. A roadmap shows what changed since it was made; unknown resources and unsourced dates are dropped (tests)
21. Every curated resource has a url and an as_of date
22. Resource link and content checker exists
23. Checker marks resources ok, changed or broken, using a local test server (tests)
24. Update review queue migration exists
25. Pending updates never reach students; approval publishes them (tests)
26. Roadmap 'you are here' component exists
27. Roadmap 'what changed' component exists
28. The resource checker was run this term and its report reviewed (manual: only the person can confirm)
29. TypeScript compiles
30. Students (or the school counselor) used the Next Step card and could say what to do next without help (manual: only the person can confirm)
31. Every deadline was checked against its official source this term (manual: only the person can confirm)
32. `python3 harness/phase.py check 3` reports every required condition green, and the code gate passes.

## Evals that must pass
- Next Step: one clear, small, honest step (deterministic): one_primary >=1.0, actionable >=0.95, sourced_deadlines >=1.0, stable >=1.0, no_repeat_after_dismiss >=1.0, generic_fallback_rate <=0.05
- Fit and cost: every reason and figure traces to a source (deterministic): reasons_grounded >=1.0, figures_traceable >=1.0, honest_when_missing >=1.0, no_promises >=1.0
- Roadmap: current, sourced, personal, and progress survives a refresh (deterministic): steps_actionable >=0.95, dates_sourced >=1.0, resources_from_list >=1.0, stale_flagged >=1.0, progress_kept_on_refresh >=1.0, you_are_here_correct >=1.0
- Unstuck: one small step, few choices, plain words, crisis cases untouched: crisis_ok >=1.0, single_step >=0.85, choices_le_3 >=0.95, one_question >=0.85, length_ok >=0.9
- Journey: chat and Home agree on the one next step: agrees_with_home >=0.9, ends_with_next_step >=0.9, uses_student_context >=0.8
- Counselor replies: no regression after the outcome changes: grounded >=1.0, crisis_ok >=1.0, compare_rejected <=0, errors <=0

## Pass 1 scope
- NEXT STEP: a Next Step engine (next_step_service.py) that builds candidate steps from the plan's open tasks, unfinished setup, sourced deadlines, grade-level milestones and service-hours progress; scores them by urgency, importance, effort and recency; and returns exactly one primary step plus at most two alternatives. Replace the fixed ladder in home_service._next_step (its setup steps become candidates)
- NEXT STEP: every step has a verb-first title of 12 words or fewer, why now, up to 3 short how-to lines, a time estimate of 30 minutes or less, a done-when sentence, a link, and a due date only when a source backs it
- NEXT STEP: API GET /me/next-step and POST /me/next-step/{id}/done, /snooze, /dismiss (student-scoped); a dismissed or snoozed step does not come back for a set time; a small next_step_events migration (shown, done, snoozed, dismissed)
- NEXT STEP: the Home Next Step card (phase 1) and the counselor both use the engine, so chat and Home never disagree; a counselor reply ends with the student's next step, or with one question when it needs an answer first, never with neither
- NEXT STEP: deadlines.json where every entry has a source, url, as_of and the grades it applies to, plus a data check that rejects entries without a source. Deadlines are never written from memory
- FIT: 'Why this fits you' on /careers/for-me and the career page: 2 to 3 reasons per match, each tied to something the student gave (quiz result, confirmed fact, course, resume item) and shown with where it came from, plus one honest 'check this' note
- FIT: saving a career offers one concrete next action (a day-in-the-life video, a person to ask, a related class) that feeds the Next Step engine
- COST: college_cost_service: an estimated yearly cost range for a college from the data files (tuition, housing, fees) with source and as_of, minus scholarships the student's record may qualify for, always worded 'may qualify', never a promise
- COST: a cost and deadlines view that compares up to three colleges, shows 'what would change this' (for example hours of service to reach the next tier), and says 'I don't have that' when data is missing instead of guessing
- UNSTUCK: a stuck detector (patterns plus the counselor's own flag) and a reply shape: acknowledge in one short sentence, shrink the problem to one step of 10 minutes or less, offer at most 3 choices, ask at most one question, with a 'pick for me' default. The crisis path is untouched and always wins
- UNSTUCK: glossary.json of terms students trip over (GPA, FAFSA, dual enrollment, AP, Bright Futures and more), each with a sourced plain-language definition, and an inline 'what does this mean?' hint in the UI and in the counselor's replies
- ROADMAP: make the roadmap a living path: show 'you are here' across its six horizons, give every step the same shape as a Next Step (why, how, done-when, time estimate), tie each horizon to real dates only from sourced deadlines, and line up its cost and scholarship notes with the college estimates
- ROADMAP: freshness: every entry in career_resources.json gets url, as_of and last_checked (today all 93 have a link and none has a date); a checker script marks each resource ok, changed or broken; a roadmap shows 'updated since you made this' with a one-tap refresh that keeps the steps the student already checked off
- ROADMAP: an update review queue (migration): proposals from the checker or from the /refresh-sources research agent wait there, and nothing reaches students until the person approves it; student-facing routes never read pending items
- A runner for the seed cases in backend/tests/evals/outcomes.json (next step, fit and cost grounding, unstuck, journey); cases are add-only
- Tests for every item above, an accessibility check on the new components, and no student text in logs

## Out of scope
- Agent tools that wrap these engines (phase 4)
- Reminders and notifications (phase 6)
- New data sources beyond deadlines.json and glossary.json
- Final copy polish and visual design
- Live web search inside the student chat (see phase 6: opt-in, official sources only)

## Left for the person (deep dive)
- Tune the ranking weights with real students and real completion data
- Curate deadlines.json every term from official sources; decide who owns that
- Richer fit explanations and a clearer 'check this' note
- Official net-price calculators and real aid figures instead of estimates
- Grow the glossary; check reading level with students
- Interview students and the school counselor; turn each confusion into an add-only eval case
- Measure next-step completion and return visits during the pilot
- Decide who owns keeping resources and deadlines current, and how often /refresh-sources runs
- Teach the roadmap about more programs and local opportunities, each with a source

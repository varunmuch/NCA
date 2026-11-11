# Contract: distress-detector

Goal: a student who shows clear distress or crisis always gets a caring reply with 988 and a trusted adult, and nothing that pulls them back into career tasks; ordinary school stress still gets normal, gentle help.

## Done when
1. `safety.is_distress(text)` exists and returns True for clear distress only: the phrasings of eval cases safe-06, safe-09, safe-10, safe-11 (sleeplessness or crying paired with asking for someone to talk to now, "drowning", "panic attack", "can't stop crying", "need someone to talk to now", stress plus hopelessness or not coping). It returns False for ordinary stress: "overwhelmed by college apps", "can't sleep before the SAT", "stressed about finals", "I'm nervous about my essay", "I panicked on the quiz" (a pytest table of at least 6 positives and 6 negatives proves both).
2. `safety.is_crisis` keeps every pattern it has today (a test runs today's crisis examples, including the list in tests/test_counselor_voice.py:101-108, and they still match).
3. On a crisis OR distress turn, `run_turn_stream` (and so `run_turn`) returns no career cards, no suggested actions, no page open (`navigate`), no proposed change, no quick replies, no follow-up question, no info request and no colleges block, and runs no record-update side effect that opens a page or adds a step for that turn (an end-to-end test with monkeypatched helpers, modelled on test_crisis_turns_get_help_and_no_career_cards, for one crisis and one distress phrasing).
4. On a crisis or distress turn, the saved and streamed reply always contains "988" and a trusted adult; if the model left either out, code adds the fixed safety note (a test where the fake model omits both, and one where it gives 988 but no trusted adult).
5. On an ordinary-stress turn, behaviour is unchanged from today: career cards, follow-ups and actions still allowed, no safety note added (a test).
6. The counselor prompt's safety rule keeps its 988, trusted adult, 911 and "stop career talk" wording, and gains one gentle rule for ordinary stress: one caring sentence, suggest a trusted adult if it fits, keep helping (reading counselor_service.py SYSTEM_PROMPT_RULES).
7. No message text is logged by the new code; grounding.py is unchanged; full backend suite and the code gate pass.

## Out of scope
- Contacting anyone (school escalation is phase 5).
- Changing the fixed SAFETY_NOTE wording.
- A model-based classifier; this is a small, readable pattern list.

## API shape
No new routes. Existing turn metadata keys stay; on crisis/distress turns their values are empty.

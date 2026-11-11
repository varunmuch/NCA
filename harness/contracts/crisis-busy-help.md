Superseded by crisis-net-v2 on 2026-11-11; do not build separately.

# Contract: crisis-busy-help

Goal: a student whose crisis or distress message hits a busy, timed-out or failed model call still gets 988, Crisis Text Line and a trusted adult right away, instead of only "try again in a minute".

## Done when
1. **Care turn, busy or error.** In `run_turn_stream` (`backend/app/services/counselor_service.py`), when `safety.needs_care(text)` is True and the model step raises `LLMBusy`, `asyncio.TimeoutError` or any other exception (the `except` at ~1037), the turn ends with a reply built in code (no model call) that contains `safety.SAFETY_NOTE` word for word, so it has "988", a trusted adult matching `safety.TRUSTED_ADULT` (whole word) and, once crisis-net-v2 condition 4 lands, "741741". Until then the reply also contains "741741" and "Crisis Text Line" itself (text "HOME to 741741"); after crisis-net-v2 lands it must not show either twice. The reply may also say the counselor is busy and to try again. Test: a no-model pytest in `backend/tests/test_crisis_busy_help.py`, parametrized over `LLMBusy`, `asyncio.TimeoutError` and `LLMError`, with a monkeypatched `chat_stream` that raises, asserts the final event's reply has "988", "741741", "Crisis Text Line" and a `TRUSTED_ADULT` match, and that no career cards, suggested actions, quick replies, plan change or facts come with it.
2. **Streamed and saved.** On a care turn in condition 1, the help text is sent to the student as a `delta` event and is in the final event's `assistant_message.content` and `error` text, and it is saved as an assistant message in that conversation (it is still there when the conversation is loaded again); `POST /me/conversations/{id}/retry` still answers the student's original message afterward. Test: in the same file, the streamed deltas joined, the final event, and `get_messages(conversation_id)` each contain "988" and "741741"; a following `run_turn(..., retry=True)` with a working fake model answers the student's message instead of raising "There is no unanswered message to retry."
3. **Both paths.** The same holds for the non-streaming path (`run_turn`, used by `POST /me/counselor/messages` and the retry route) and for a care turn sent with a module `action`. Test: the condition 1 test also runs through `run_turn` and with `action` set to one of `MODULE_ACTIONS`.
4. **Non-care turns unchanged.** When `needs_care(text)` is False, a busy model still gives exactly `BUSY_MESSAGE` and any other error still gives "The counselor couldn't answer just now. Please try again.", with no 988 or 741741 added and nothing new saved. Test: a no-model test with an ordinary message ("what do nurses earn?") for both `LLMBusy` and `LLMError`.
5. **No weakening, no text in logs.** No pattern in `safety.py` (`CRISIS`, `DISTRESS`, `STRAIN`, `ASKS_FOR_PERSON`, `TRUSTED_ADULT`) is removed or narrowed, no existing part of `SAFETY_NOTE` is removed or reworded, and `grounding.py` and `_validate_output` are unchanged (`git diff` shows no change to them except crisis-net-v2's additions). The new code logs no message text, reply text or pattern name: a no-model test using `caplog` on a busy care turn finds neither the student's message nor "988" in any log record. The full backend suite and `python3 harness/eval_code.py --gate <label>` pass.

## Out of scope
- Plan, roadmap and other routes that return `BUSY_MESSAGE` without the student's message text (`backend/app/api/student_routes.py` ~971, ~1037); no care check is possible there.
- Changing what counts as crisis or distress (crisis-net-v2 does that) and multi-turn detection.
- Changing `BUSY_MESSAGE`, the GPU gate in `backend/app/core/llm.py`, or its limits.
- Staff notices or escalation; frontend layout changes beyond showing the existing `error`/assistant text.

## API shape
- None. Event and response shapes are unchanged; on a care turn the `error` text and `assistant_message.content` carry the help text, and `assistant_message.id` is the saved message's id.

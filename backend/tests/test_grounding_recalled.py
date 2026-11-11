"""Recalled past-chat words ground only self-facts; sourced knowledge grounds everything."""

from app.memory.service import STUDENT_CHARS, _clip, _memory_lines
from app.services import context_service, grounding


class _Hit:
    source_type = "turn"
    occurred_at = __import__("datetime").datetime(2026, 1, 2)
    content = "Student: " + "word " * 600 + "\nCounselor: ok"


def test_recalled_deadline_does_not_ground():
    reply, removed = grounding.ground_reply(
        "The FAFSA deadline is March 3.", "", recalled="the FAFSA deadline is March 3"
    )
    assert removed and "March 3" not in reply


def test_recalled_award_and_url_do_not_ground():
    recalled = "I won the Rotary Leadership Award, see example.org/apply"
    for text in ("You won the Rotary Leadership Award.", "Apply at example.org/apply."):
        assert grounding.ungrounded_claims(text, "", recalled=recalled)


def test_recalled_gpa_and_money_ground():
    recalled = "my GPA is 3.4 and I saved $2,000"
    assert not grounding.ungrounded_claims("With your GPA of 3.4 you look good.", "", recalled=recalled)
    assert not grounding.ungrounded_claims("You saved $2,000 already.", "", recalled=recalled)


def test_current_conversation_still_grounds_dates():
    corpus = "the FAFSA deadline is March 3"
    assert not grounding.ungrounded_claims("The deadline is March 3.", corpus, recalled="")
    assert grounding.ungrounded_claims("The deadline is March 3.", "", recalled="")


def test_knowledge_passage_grounds_all_kinds():
    context = {"profile_text": "", "documents_text": "", "candidates_text": "", "turns": [],
               "knowledge_text": "<reference_passages>\n- Pell Grant (studentaid.gov, as of 2026-01-05): the Pell Grant max is $7,395; apply by June 30.\n</reference_passages>"}
    corpus = context_service.grounding_corpus(context, "hi")
    reply, removed = grounding.ground_reply("The Pell Grant max is $7,395. Apply by June 30.", corpus)
    assert not removed and "June 30" in reply


def test_student_text_is_the_clipped_text_the_prompt_showed():
    lines, student_lines, _ = _memory_lines([_Hit()])
    assert student_lines[0] == _clip(student_lines[0], STUDENT_CHARS)
    assert student_lines[0] in lines[0]

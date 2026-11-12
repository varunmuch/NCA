"""Phase 3 follow-ups: paragraph breaks, next-step tail scrub, sourced "changed" rows, script memory."""

import pytest

from app.services import counselor_service, next_step_service, roadmap_service, unstuck, update_queue


def test_limit_questions_keeps_paragraph_breaks():
    assert unstuck.limit_questions("It is okay.\n\nTry this: pick one?\n\nAnd this?") == "It is okay.\n\nTry this: pick one?"


def test_limit_questions_plain_text_unchanged():
    assert unstuck.limit_questions("One. Two?") == "One. Two?"


def test_tail_strips_foreign_script_():
    step = {"title": "Finish your service/小时 log"}
    assert "小时" not in next_step_service.with_next_step_tail("Hi.", "", step)
    assert next_step_service.with_next_step_tail("Hi.", "", step).endswith("Your next step: Finish your service log.")


def test_tail_kept_when_question_asked_so_chat_agrees_with_home():
    assert next_step_service.with_next_step_tail("Hi?", "", {"title": "Do x"}) == "Hi?\n\nYour next step: Do x."


def test_changed_row_with_url_needs_source():
    with pytest.raises(ValueError):
        update_queue.validate("changed", {"url": "https://x.org"})
    update_queue.validate("changed", {"url": "https://x.org", "source": "s", "as_of": "2026-01-01"})
    update_queue.validate("changed", {})


def test_unsourced_changed_row_cannot_change_url():
    res = [{"id": "r1", "url": "https://good.org", "title": "T"}]
    bad = [{"data_file": roadmap_service.RESOURCES_FILE, "target_id": "r1", "change": "changed", "entry": {"url": "https://evil.example"}}]
    assert roadmap_service.apply_updates(res, bad)[0]["url"] == "https://good.org"
    ok = [{**bad[0], "entry": {"url": "https://new.org", "source": "s", "as_of": "2026-01-01"}}]
    assert roadmap_service.apply_updates(res, ok)[0]["url"] == "https://new.org"


def test_recent_student_text_uses_last_five_user_turns():
    turns = [{"role": "user", "content": "我想当医生"}] + [{"role": "assistant", "content": "a"}, {"role": "user", "content": "x"}] * 3
    assert "医生" in counselor_service.recent_student_text({"turns": turns}, "ok", count=5)
    assert "医生" not in counselor_service.recent_student_text({"turns": turns}, "ok", count=3)

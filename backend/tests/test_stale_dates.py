"""chat-quality 7b: past-dated plan items are flagged or expired, never deleted (fixed today)."""

from datetime import date

from app.services import next_step_service as ns
from app.services import roadmap_service, stale_dates

TODAY = date(2026, 11, 12)


def test_month_only_uses_the_school_year():
    assert stale_dates.is_past("Sign up for the PSAT in October", TODAY)
    assert not stale_dates.is_past("Sign up for the PSAT in November", TODAY)
    assert not stale_dates.is_past("Apply for the summer program in March", TODAY)
    assert stale_dates.is_past("Ask about it in January", date(2026, 2, 3))
    assert not stale_dates.is_past("Join a club", TODAY)


def test_explicit_dates():
    assert stale_dates.is_past("Turn it in by 2026-10-01", TODAY)
    assert not stale_dates.is_past("Turn it in by 2026-12-01", TODAY)
    assert stale_dates.is_past("Register by October 15", TODAY)
    assert not stale_dates.is_past("Register by December 1, 2026", TODAY)
    assert stale_dates.is_past("Retake it in May 2025", TODAY)


def test_mixed_dates_are_not_past_while_one_is_ahead():
    assert not stale_dates.is_past("Register in October or by December 1", TODAY)


def test_plan_content_is_flagged_not_deleted():
    content = {"next_steps": [{"title": "Sign up for the PSAT in October"}, {"title": "Visit a college"}], "title": "x"}
    flagged = stale_dates.flag_content(content, TODAY)
    assert len(flagged["next_steps"]) == 2 and flagged["next_steps"][0]["past"] is True and "past" not in flagged["next_steps"][1]
    assert "past" not in content["next_steps"][0]  # the stored plan is untouched


def test_past_task_never_becomes_the_next_step():
    plan = {"id": 1, "status": "saved", "content": {}}
    tasks = [{"id": 1, "title": "Sign up for the PSAT in October", "due_date": None, "updated_at": None}, {"id": 2, "title": "Visit a college", "due_date": None, "updated_at": None}]
    assert [s["id"] for s in ns.task_candidates(tasks, plan, TODAY)] == ["task:2"]


def test_roadmap_step_is_flagged():
    step = roadmap_service._roadmap_step("x", "next_2_weeks", "goal", "Sign up for the PSAT in October", False, TODAY)
    assert step["past"] is True and step["title"]
    assert roadmap_service._roadmap_step("x", "next_2_weeks", "goal", "Visit a college", False, TODAY)["past"] is False

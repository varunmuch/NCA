from datetime import date

from app.services import roadmap_service as rs

SLUG = "nurse"


def content(steps_by_label, done=None):
    return {"ladder": [{"horizon": label, "goal": f"Goal for {label}", "steps": steps} for label, steps in steps_by_label.items()], "done_steps": done or {}}


def test_you_are_here_is_first_horizon_with_open_steps():
    c = content({"Next 2 weeks": ["Ask a nurse about her day."], "This semester": ["Join the health club."]})
    path = rs.build_path(SLUG, c)
    assert [h["current"] for h in path] == [True, False, False, False, False, False]
    done = {rs.step_key("Ask a nurse about her day."): {"text": "Ask a nurse about her day.", "horizon": "Next 2 weeks"}}
    path = rs.build_path(SLUG, content({"Next 2 weeks": ["Ask a nurse about her day."], "This semester": ["Join the health club."]}, done))
    assert path[0]["steps"][0]["done"] and path[1]["current"] and not path[0]["current"]


def test_all_done_points_at_last_horizon_with_steps():
    texts = {"Next 2 weeks": ["Do a."], "This semester": ["Do b."]}
    done = {rs.step_key(t[0]): {"text": t[0], "horizon": h} for h, t in texts.items()}
    path = rs.build_path(SLUG, content(texts, done))
    assert [h["key"] for h in path if h["current"]] == ["this_semester"]


def test_six_horizons_and_steps_have_next_step_shape():
    path = rs.build_path(SLUG, content({"Next 2 weeks": ["Call a local clinic and ask about volunteering."]}))
    assert [h["horizon"] for h in path] == rs.HORIZONS
    step = path[0]["steps"][0]
    for field in ("id", "title", "why", "how", "minutes", "done_when", "href", "cta", "due_date", "source"):
        assert field in step
    assert step["minutes"] <= 30 and len(step["how"]) <= 3 and len(step["title"].split()) <= 12 and step["due_date"] is None


def test_refresh_keeps_checked_steps_even_if_new_text_differs():
    old_text = "Shadow a nurse for a morning."
    old = content({"Next 2 weeks": [old_text]}, {rs.step_key(old_text): {"text": old_text, "horizon": "Next 2 weeks"}})
    new = content({"Next 2 weeks": ["Watch a day-in-the-life video."], "After high school": ["Apply to a nursing program."]})
    merged = rs.merge_progress(old, new)
    assert rs.step_key(old_text) in merged["done_steps"]
    path = rs.build_path(SLUG, merged)
    assert any(s["done"] and s["title"].startswith("Shadow") for s in path[0]["steps"])
    assert any(not s["done"] for s in path[0]["steps"])


def test_refresh_with_same_text_does_not_duplicate_or_uncheck():
    t = "Join the health club."
    old = content({"This semester": [t]}, {rs.step_key(t): {"text": t, "horizon": "This semester"}})
    merged = rs.merge_progress(old, content({"This semester": [t]}))
    assert merged["ladder"][0]["steps"] == [t]
    assert rs.build_path(SLUG, merged)[1]["steps"][0]["done"]


def test_dates_come_only_from_sourced_deadlines_for_the_grade():
    deadlines = [
        {"id": "a", "title": "FAFSA opens", "date": "2026-11-20", "grades": [12], "source": "studentaid.gov", "url": "https://studentaid.gov", "as_of": "2026-11-01"},
        {"id": "b", "title": "Other grade", "date": "2026-11-20", "grades": [9], "source": "s", "url": "https://x.org", "as_of": "2026-11-01"},
        {"id": "c", "title": "Past", "date": "2026-01-01", "grades": [12], "source": "s", "url": "https://x.org", "as_of": "2026-01-01"},
    ]
    dates = rs.horizon_dates(deadlines, 12, date(2026, 11, 12))
    assert list(dates) == ["next_2_weeks"] and dates["next_2_weeks"][0]["title"] == "FAFSA opens"
    assert rs.horizon_dates(deadlines, None, date(2026, 11, 12)) == {}
    assert rs.horizon_dates([], 12, date(2026, 11, 12)) == {}


def test_steps_with_unsourced_dates_are_dropped():
    steps = ["Apply by March 1 for the grant.", "Email the club by 2026-11-20.", "Talk to your counselor."]
    assert rs.drop_unsourced_dates(steps, {"2026-11-20"}) == ["Email the club by 2026-11-20.", "Talk to your counselor."]

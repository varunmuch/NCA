import json
from datetime import date, datetime, timedelta, timezone

from app.services import next_step_service as ns

TODAY = date(2026, 11, 12)
NOW = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
PLAN = {"id": 4, "status": "saved", "content": {}}
DONE_PROFILE = {"onboarding_completed": True, "interest_scores": {"R": 1}, "grade_level": "11th grade"}
FULL_RECORD = {"missing": [], "major_minor": {"options": [1]}, "service_hours": 80}


def deadline(**over):
    return {"id": "d1", "title": "the spring form", "date": "2026-11-20", "grades": [11], "source": "A School", "url": "https://example.org/d", "as_of": "2026-10-01", **over}


def cands(profile=DONE_PROFILE, record=FULL_RECORD, plan=PLAN, tasks=(), deadlines=()):
    return ns.setup_candidates(profile, record, plan, 0) + ns.task_candidates(list(tasks), plan, TODAY) + ns.deadline_candidates(list(deadlines), 11, TODAY) + ns.milestone_candidates(11)


def test_one_primary_and_at_most_two_alternatives_with_nothing_to_do():
    out = ns.rank([], set())
    assert out["primary"]["id"] == ns.FALLBACK_ID and out["alternatives"] == []
    many = ns.rank(cands(record={"missing": [{"key": "transcript"}, {"key": "resume"}, {"key": "hours"}]}, plan=None), set())
    assert len(many["alternatives"]) == 2 and many["primary"]["id"] == "setup:transcript"


def test_every_step_is_small_and_shaped():
    tasks = [{"id": 1, "title": "Ask your counselor about " + "very " * 20 + "long classes", "due_date": None, "updated_at": None}]
    for step in cands(record={"missing": [{"key": "transcript"}, {"key": "resume"}, {"key": "hours"}]}, tasks=tasks, deadlines=[deadline()]):
        assert 0 < len(step["title"].split()) <= 12
        assert len(step["how"]) <= 3 and step["how"]
        assert 0 < step["minutes"] <= 30
        assert step["done_when"] and step["why"] and step["href"]


def test_urgent_sourced_deadline_outranks_setup_and_shows_its_source():
    out = ns.rank(cands(record={"missing": [{"key": "transcript"}]}, deadlines=[deadline()]), set())
    assert out["primary"]["id"] == "deadline:d1"
    assert out["primary"]["due_date"] == "2026-11-20" and out["primary"]["source"]["url"] == "https://example.org/d"
    far = ns.rank(cands(record={"missing": [{"key": "transcript"}]}, deadlines=[deadline(date="2027-02-01")]), set())
    assert far["primary"]["id"] == "setup:transcript"


def test_due_date_only_from_a_sourced_deadline():
    tasks = [{"id": 1, "title": "Join the coding club", "due_date": date(2026, 11, 14), "updated_at": None}]
    assert all(step["due_date"] is None for step in cands(tasks=tasks))


def test_unsourced_deadlines_are_dropped(tmp_path):
    path = tmp_path / "d.json"
    path.write_text(json.dumps([deadline(), deadline(id="x", source=""), deadline(id="y", url="nope"), deadline(id="z", as_of=""), deadline(id="w", date="soon")]))
    assert [d["id"] for d in ns.load_deadlines(path)] == ["d1"]
    assert ns.load_deadlines(tmp_path / "missing.json") == []
    assert json.loads(ns.DEADLINES_PATH.read_text()) == [] or all(ns.load_deadlines())


def test_works_with_zero_deadlines_and_is_stable():
    first = ns.rank(cands(), set())
    assert first == ns.rank(list(reversed(cands())), set())
    assert first["primary"]["kind"] in ("milestone", "explore")


def test_shorter_wins_a_tie_on_effort():
    a = ns._step("a", "task", "Do a", "w", ["x"], 5, "d", "/", "c", importance=0.5)
    b = ns._step("b", "task", "Do b", "w", ["x"], 25, "d", "/", "c", importance=0.5)
    assert ns.rank([b, a], set())["primary"]["id"] == "a"


def test_dismiss_and_snooze_hide_for_a_while_then_return():
    cs = cands(record={"missing": [{"key": "transcript"}]})
    events = [{"step_id": "setup:transcript", "kind": "dismissed", "at": NOW - timedelta(days=2)}]
    assert "setup:transcript" in ns.quiet_ids(events, NOW)
    assert ns.rank(cs, ns.quiet_ids(events, NOW))["primary"]["id"] != "setup:transcript"
    snoozed = [{"step_id": "setup:transcript", "kind": "snoozed", "at": NOW - timedelta(days=2)}]
    assert "setup:transcript" in ns.quiet_ids(snoozed, NOW)
    assert "setup:transcript" not in ns.quiet_ids([{**snoozed[0], "at": NOW - timedelta(days=4)}], NOW)
    assert "setup:transcript" not in ns.quiet_ids([{"step_id": "setup:transcript", "kind": "shown", "at": NOW}], NOW)


def test_saved_career_candidates_map_to_engine_shape():
    item = {"id": "saved-career:graphic-designer:video", "source": "saved_career", "career_slug": "graphic-designer", "title": "Watch a day-in-the-life video", "why": "A short video shows the work.", "how": [], "minutes": 5, "done_when": "You wrote one thing you noticed.", "link": "https://example.org/v", "due": "2026-12-01", "importance": 0.3}
    [step] = ns.saved_career_candidates([item])
    assert step["id"] == item["id"] and step["kind"] == "saved_career" and step["minutes"] == 5
    assert step["href"] == "https://example.org/v" and step["due_date"] is None  # no source backs `due`
    assert 1 <= len(step["how"]) <= 3 and step["done_when"]
    assert ns.rank([step], set())["primary"]["id"] == item["id"]


def test_saved_career_failure_never_removes_the_step(monkeypatch):
    import asyncio

    from app.services import career_fit_service

    async def boom(*args, **kwargs):
        raise RuntimeError("db")

    monkeypatch.setattr(career_fit_service, "candidates_from_saved_careers", boom)
    assert asyncio.run(ns._saved_career_steps("s")) == []

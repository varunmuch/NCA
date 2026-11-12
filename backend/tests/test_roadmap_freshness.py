from datetime import datetime, timezone

from app.services import roadmap_service as rs

F = rs.RESOURCES_FILE


def upd(target, change, entry=None, file=F):
    return {"data_file": file, "target_id": target, "change": change, "entry": entry or {}}


def test_broken_hidden_and_changed_patched_only_from_approved():
    resources = [{"id": "a", "title": "A", "url": "https://a.org"}, {"id": "b", "title": "B", "url": "https://b.org"}, {"id": "c", "title": "C", "url": "https://c.org"}]
    out = rs.apply_updates(resources, [upd("a", "broken"), upd("b", "changed", {"url": "https://new.b.org", "source": "s", "as_of": "2026-01-01", "evil": "x"})])
    assert [r["id"] for r in out] == ["b", "c"]
    assert out[0]["url"] == "https://new.b.org" and "evil" not in out[0]
    assert rs.apply_updates(resources, []) == resources


def test_whats_new_lists_only_updates_that_touch_the_roadmap():
    approved = [upd("a", "broken"), upd("zzz", "changed"), upd("fafsa", "add", {"title": "FAFSA opens"}, rs.DEADLINES_FILE)]
    news = rs.whats_new(approved, {"a"}, {"a": "Khan"})
    assert [n["id"] for n in news] == ["a", "fafsa"] and news[0]["title"] == "Khan"


def test_since_uses_latest_of_generated_and_seen():
    class R:
        updated_at = datetime(2026, 11, 1)
        content = {"seen_updates_at": "2026-11-10T00:00:00+00:00"}

    assert rs._since(R) == datetime(2026, 11, 10, tzinfo=timezone.utc)
    R.content = {}
    assert rs._since(R) == datetime(2026, 11, 1, tzinfo=timezone.utc)


def test_unknown_resources_are_dropped_by_clean():
    resources = [{"id": "a", "title": "A", "section_label": "x", "description": "d"}]
    raw = {"headline": "h", "where_you_are": "w", "first_step": "f", "ladder": {}, "picked_resources": [{"id": "a", "why": "ok"}, {"id": "made-up", "why": "no"}, {"id": "a", "why": "dup"}]}
    out = rs._clean(raw, resources)
    assert [p["id"] for p in out["picked_resources"]] == ["a"]


def test_cost_notes_use_the_cost_service_and_skip_unknown(monkeypatch):
    def estimate(college_id, record):
        if college_id != "ucf":
            return None
        return {"id": "ucf", "name": "UCF", "yearly_cost": {"net_price": 1}, "scholarships": {"may_qualify": [{"wording": "You may qualify."}]}, "cost_after_scholarships_note": "a maybe"}

    monkeypatch.setattr(rs.college_cost_service, "estimate", estimate)
    notes = rs.cost_notes([{"id": "ucf"}, {"id": "nope"}, {"name": "no id"}])
    assert [n["id"] for n in notes] == ["ucf"] and notes[0]["scholarships"][0]["wording"] == "You may qualify."


def test_refresh_and_step_routes_are_student_scoped():
    from app.api import student_routes

    for name in ("roadmap_step_done", "roadmap_step_undo", "refresh_career_roadmap"):
        assert "student_id" in getattr(student_routes, name).__code__.co_varnames

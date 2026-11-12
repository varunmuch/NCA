"""College cost: figures trace to a data row, missing data says so, 'may qualify' never a promise."""

import json

from app.services import college_cost_service as cost
from app.services import college_match

RECORD = {"service_hours": 60, "tests": {"sat": 1100}, "academics": None, "resume": None}


def _with_price():
    return next(c for c in college_match.colleges() if isinstance(c.get("net_price"), (int, float)) and college_match.college_scholarships(c["id"]))


def test_figure_matches_data_row_with_source_and_as_of():
    row = _with_price()
    result = cost.estimate(row["id"], RECORD)
    yearly = result["yearly_cost"]
    assert yearly["estimate"] == row["net_price"]
    assert yearly["source"] and yearly["as_of"] and yearly["url"]
    assert any("don't have" in note for note in yearly["missing"])


def test_missing_net_price_says_so_never_guesses():
    row = next(c for c in college_match.colleges() if c.get("net_price") is None)
    result = cost.estimate(row["id"], RECORD)
    assert result["yearly_cost"]["estimate"] is None and result["yearly_cost"]["low"] is None
    assert "I don't have that" in result["yearly_cost"]["missing"][0]


def test_scholarships_are_may_qualify_and_not_subtracted():
    result = cost.estimate(_with_price()["id"], RECORD)
    assert result["cost_after_scholarships"] is None
    assert "don't have award amounts" in result["cost_after_scholarships_note"]
    blob = json.dumps(result).lower()

    for award in result["scholarships"]["may_qualify"]:
        assert award["wording"] == "You may qualify."

    for phrase in ("you will get", "you qualify for", "guaranteed", "you'll receive"):
        assert phrase not in blob


def test_what_would_change_uses_hours_gap():
    notes = cost.estimate(_with_price()["id"], RECORD)["what_would_change"]
    assert any("15 more service hours" in n for n in notes)  # 75 - 60


def test_deadlines_missing_say_so(monkeypatch, tmp_path):
    monkeypatch.setattr(cost, "DEADLINES_PATH", tmp_path / "none.json")
    assert cost.estimate(_with_price()["id"], RECORD)["deadlines"]["missing"].startswith("Application deadlines: I don't have that")


def test_unsourced_deadline_is_dropped(monkeypatch, tmp_path):
    cid = _with_price()["id"]
    full = {"title": "y", "date": "2027-02-01", "grades": [12], "source": "s", "url": "https://example.org", "as_of": "2026-10-01"}
    path = tmp_path / "d.json"
    path.write_text(json.dumps([{"id": "a", "college_id": cid, "title": "x", "date": "2027-01-15"}, {"id": "b", "college_id": cid, **full}, {"id": "c", "college_id": "other", **full}, {"id": "d", **full}]))
    monkeypatch.setattr(cost, "DEADLINES_PATH", path)
    items = cost.estimate(cid, RECORD)["deadlines"]["items"]
    assert [i["id"] for i in items] == ["b"]


def test_both_loaders_agree_on_one_schema(tmp_path):
    import datetime

    from app.services import next_step_service as ns

    full = {"id": "b", "college_id": "c1", "title": "y", "date": "2027-02-01", "grades": [12], "source": "s", "url": "https://example.org", "as_of": "2026-10-01"}
    path = tmp_path / "d.json"
    path.write_text(json.dumps([full]))
    assert ns.load_deadlines(path) == [full] == ns.load_deadlines(path, college_id="c1")
    assert ns.load_deadlines(path, college_id="c2") == []
    assert ns.deadline_candidates([full], 12, datetime.date(2027, 1, 1)) == []  # a college's date is not a general step


def test_compare_caps_at_three_and_lists_unknown():
    ids = [c["id"] for c in college_match.colleges()[:5]]
    result = cost.compare(ids + ["nope"], RECORD)
    assert len(result["colleges"]) == 3
    assert cost.compare(["nope"], RECORD)["unknown_ids"] == ["nope"]

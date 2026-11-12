import json

from app.api import student_routes
from app.services import counselor_service as cs
from app.services import glossary_service as g
from tests.care_fakes import Turns

FAFSA = {"term": "FAFSA", "aliases": ["Free Application for Federal Student Aid"], "definition": "A form to ask for money for college.", "source": "Fixture agency", "url": "https://example.org/fafsa", "as_of": "2026-10-01"}
GPA = {**FAFSA, "term": "GPA", "aliases": [], "definition": "Your average grade."}


def test_shipped_file_has_only_sourced_entries():
    data = json.loads(g.GLOSSARY_PATH.read_text())
    assert len(g.load()) == len(data)


def test_unsourced_entries_are_ignored(tmp_path):
    path = tmp_path / "g.json"
    path.write_text(json.dumps([FAFSA, {**GPA, "source": ""}, {**GPA, "term": "AP", "url": "nope"}, {**GPA, "term": "SAT", "as_of": ""}, "x"]))
    assert [e["term"] for e in g.load(path)] == ["FAFSA"]
    assert g.load(tmp_path / "none.json") == []


def test_terms_are_found_with_aliases_and_in_order():
    hints = g.hints_for("Your gpa matters, and the free application for federal student aid too. Not GPAs.", [FAFSA, GPA])
    assert [h["term"] for h in hints] == ["GPA", "FAFSA"]
    assert set(hints[0]) == {"term", "definition", "source", "url"}
    assert g.hints_for("nothing here", [FAFSA]) == [] and g.hints_for("FAFSAS", [FAFSA]) == []


def test_lookup():
    assert g.lookup("fafsa", [FAFSA])["definition"] == FAFSA["definition"]
    assert g.lookup("nope", [FAFSA]) is None


def test_route_returns_sourced_terms_only(monkeypatch):
    import asyncio

    monkeypatch.setattr(g, "load", lambda path=None: [FAFSA])
    out = asyncio.run(student_routes.get_glossary(term="", student_id="s"))
    assert out["terms"][0]["source"] == "Fixture agency"
    assert asyncio.run(student_routes.get_glossary(term="FAFSA", student_id="s"))["url"] == FAFSA["url"]


def test_counselor_attaches_hints_as_metadata_without_changing_text(monkeypatch):
    monkeypatch.setattr(g, "load", lambda path=None: [FAFSA])
    t = Turns(monkeypatch, model="You fill out the FAFSA in senior year.")
    t.stream("what is fafsa")
    message = t.saved[-1]
    assert message.metadata_json["glossary"][0]["term"] == "FAFSA"
    assert "A form to ask" not in message.content

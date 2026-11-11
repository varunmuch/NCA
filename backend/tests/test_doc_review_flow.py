import asyncio

from app.db.models import StudentFact
from app.services import student_service as ss
from app.services.context_service import profile_text
from app.services.doc_parse import structure
from app.services.doc_parse.types import Cell, ParsedDocument, ParsedPage


class FakeResult:
    def __init__(self, items):
        self.items = items

    def scalars(self):
        return self

    def all(self):
        return self.items


class FakeDB:
    def __init__(self, items):
        self.items = items

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, query):
        return FakeResult(self.items)


def _fact(fid, value, status, category="course_grades"):
    return StudentFact(id=fid, student_id="s1", category=category, value=value, status=status, source_type="document", source_id="1")


def _facts(monkeypatch, items, **kwargs):
    monkeypatch.setattr(ss, "AsyncSessionLocal", lambda: FakeDB(items))
    return asyncio.run(ss.list_facts("s1", **kwargs))


def test_unconfirmed_grades_never_reach_advice(monkeypatch):
    items = [_fact(1, "Algebra II: B", "suggested"), _fact(2, "Biology: A", "confirmed"), _fact(3, "Band", "suggested", "courses")]
    facts = _facts(monkeypatch, items)

    assert [f["value"] for f in facts] == ["Biology: A", "Band"]
    text = profile_text({}, facts)
    assert "Biology: A" in text and "Algebra II" not in text


def test_review_screen_still_sees_unconfirmed_grades(monkeypatch):
    items = [_fact(1, "Algebra II: B", "suggested")]

    assert len(_facts(monkeypatch, items, for_review=True)) == 1


def _page(confidence, rows):
    table = [[Cell("Course"), Cell("Grade")]] + [[Cell(c, conf), Cell(g, conf)] for c, g, conf in rows]
    return ParsedDocument([ParsedPage(1, "", [table], confidence)])


def test_unsure_parse_asks_for_a_clearer_scan():
    blurry = structure.structure_transcript(_page(0.3, [("Algebra II", "B", 0.3)] * 4))
    few = structure.structure_transcript(_page(0.95, [("Algebra II", "B", 0.95)]))

    assert blurry.outcome == "unclear" and few.outcome == "unclear"
    assert "clearer" in blurry.message and not blurry.rows


def test_low_confidence_and_odd_grades_need_review():
    result = structure.structure_transcript(
        _page(0.9, [("Algebra II", "B", 0.95), ("Biology", "on", 0.9), ("Art", "A", 0.5), ("Band", "A", 0.95)])
    )
    by_course = {r.course: r for r in result.rows}

    assert not by_course["Algebra II"].needs_review
    assert by_course["Biology"].needs_review and by_course["Biology"].grade is None
    assert by_course["Art"].needs_review

from app.services.doc_parse import structure
from tests.scan_support import needs_models, parse_cached, truth_for

pytestmark = needs_models


def test_scan_becomes_text_with_tables_as_rows(scans):
    path = scans / "00_transcript_clean.pdf"
    truth = truth_for(path)
    parsed = parse_cached(path)

    assert parsed.pages and truth["school"].split()[0] in parsed.text
    assert any(page.tables for page in parsed.pages)

    row_lines = [line for line in parsed.text.splitlines() if " | " in line]
    assert len(row_lines) >= len(truth["rows"]) * 0.8
    assert any(truth["rows"][0]["course"] in line for line in row_lines)


def test_every_page_has_a_confidence(scans):
    parsed = parse_cached(scans / "00_transcript_clean.pdf")

    for page in parsed.pages:
        assert 0.0 < page.confidence <= 1.0


def test_clean_transcript_rows_match_the_truth(scans):
    path = scans / "00_transcript_clean.pdf"
    truth = truth_for(path)
    result = structure.structure_transcript(parse_cached(path))

    assert result.outcome in {"ok", "review"}
    found = {row.course: row.grade for row in result.rows}
    right = sum(1 for item in truth["rows"] if found.get(item["course"]) == item["grade"])
    assert right / len(truth["rows"]) >= 0.9


def test_resume_scan_has_sections(scans):
    path = next(scans.glob("*_resume_clean.*df"))
    result = structure.structure_resume(parse_cached(path))

    assert result.outcome in {"ok", "review"}
    assert "Skills" in result.sections

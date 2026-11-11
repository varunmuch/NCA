import asyncio
from pathlib import Path

from app.services import document_service as ds
from app.services.doc_parse.types import Cell, ParsedDocument, ParsedPage

SOURCE = Path(ds.__file__).read_text()


def _scan(*, rows=True, confidence=0.95):
    table = [
        [Cell("Course"), Cell("Grade"), Cell("Credit")],
        *[[Cell(c, 0.95), Cell(g, 0.95), Cell("1.0", 0.95)] for c, g in [("Algebra II", "B"), ("Biology", "A"), ("US History", "C")]],
    ]
    page = ParsedPage(1, "Maple Ridge\nAlgebra II | B | 1.0", [table] if rows else [], confidence)
    return ParsedDocument([page])


def test_source_has_no_image_requests():
    assert "image_url" not in SOURCE
    assert "_vision_transcribe_pdf" not in SOURCE


def test_scanned_pdf_goes_to_the_local_parser_and_no_image_reaches_the_model(monkeypatch, tmp_path):
    sent = []

    async def spy(*args, **kwargs):
        sent.append((args, kwargs))
        return "x"

    monkeypatch.setattr(ds, "chat_completion", spy, raising=False)
    monkeypatch.setattr(ds, "chat_json", spy)
    monkeypatch.setattr("app.services.doc_parse.engine.parse_file", lambda path: _scan())

    text, details = asyncio.run(ds._scan_to_text(tmp_path / "scan.pdf", "transcript"))

    assert not sent
    assert "Algebra II" in text
    # Grades stay out of the indexed text until the student confirms them.
    assert "| B" not in text
    assert [r["grade"] for r in details["rows"]] == ["B", "A", "C"]


def test_text_pdf_and_docx_are_unchanged(tmp_path):
    from docx import Document

    doc = Document()
    doc.add_paragraph("Robotics Club captain")
    path = tmp_path / "r.docx"
    doc.save(str(path))

    assert "Robotics Club captain" in ds._docx_text(path)
    assert ds._clean_text("a\tb") == "a b"

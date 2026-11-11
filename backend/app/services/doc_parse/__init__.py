"""
Local scan parser. Docling finds layout and tables; Tesseract reads the text.
Everything runs on this machine, offline. See engine.py and structure.py.
"""

from app.services.doc_parse.types import (
    Cell,
    ParsedDocument,
    ParsedPage,
    ResumeResult,
    Row,
    TranscriptResult,
)

__all__ = [
    "Cell",
    "ParsedDocument",
    "ParsedPage",
    "ResumeResult",
    "Row",
    "TranscriptResult",
]

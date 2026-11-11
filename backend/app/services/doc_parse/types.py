"""Plain data shapes the parser returns. No student text is ever logged."""

from dataclasses import dataclass, field


@dataclass
class Cell:
    text: str
    # Mean Tesseract word confidence for this cell, 0..1; None when no
    # word was found in it.
    confidence: float | None = None


@dataclass
class ParsedPage:
    number: int
    # Reading-order text. Table rows are kept as one line each, cells
    # separated by " | ".
    text: str
    tables: list[list[list[Cell]]] = field(default_factory=list)
    # 0..1; how sure the OCR was about the page as a whole.
    confidence: float = 0.0


@dataclass
class ParsedDocument:
    pages: list[ParsedPage]

    @property
    def text(self) -> str:
        return "\n\n".join(page.text for page in self.pages if page.text.strip())

    @property
    def confidence(self) -> float:
        if not self.pages:
            return 0.0
        return min(page.confidence for page in self.pages)


@dataclass
class Row:
    course: str
    grade: str | None
    credit: float | None
    page: int = 1
    needs_review: bool = False
    # Short reasons, safe to log (never the document text).
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "course": self.course,
            "grade": self.grade,
            "credit": self.credit,
            "page": self.page,
            "needs_review": self.needs_review,
            "reasons": self.reasons,
        }


@dataclass
class TranscriptResult:
    # "ok": rows found and sure enough; "review": rows found but some need
    # the student's eyes; "unclear": ask for a clearer scan.
    outcome: str
    rows: list[Row]
    message: str
    page_confidences: list[float]


@dataclass
class ResumeResult:
    outcome: str
    sections: dict[str, list[dict]]
    message: str
    page_confidences: list[float]

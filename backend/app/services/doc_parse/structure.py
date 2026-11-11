"""
Turn parsed scan text into transcript rows and resume sections.

The rule: never guess. A value that is missing, odd, repaired or read with
low confidence is kept but marked needs_review, and a parse the app is
unsure of asks for a clearer scan instead of returning rows.
"""

import re

from app.services.doc_parse.types import (
    Cell,
    ParsedDocument,
    ResumeResult,
    Row,
    TranscriptResult,
)

# Page confidence (0..1) below which the scan is not trusted at all.
UNCLEAR_PAGE_CONFIDENCE = 0.5
# Below this every row on the page is flagged for review.
LOW_PAGE_CONFIDENCE = 0.8
# A cell read with less confidence than this is flagged.
LOW_CELL_CONFIDENCE = 0.85
MIN_ROWS = 3

CLEAR_SCAN_MESSAGE = (
    "We couldn't read this scan well enough. Could you upload a clearer one? "
    "A flat, well-lit photo or a fresh scan works best."
)

GRADE_RE = re.compile(r"^(?:[A-D][+-]?|F|P|NP|CR|NC|I|W|WP)$")
CREDIT_RE = re.compile(r"^\d(?:\.\d{1,2})?$")
HEADER_WORDS = {"course", "grade", "credit", "credits", "subject", "class", "term", "title"}
SKIP_WORDS = ("total", "gpa", "cumulative", "page", "student", "transcript", "school", "date")
VALID_CREDITS = {0.25, 0.5, 0.75, 1.0, 1.5, 2.0}


def _repair_grade(text: str) -> str | None:
    """Common OCR slips: "B+" read as "Bt", "C" read as "Cc". Always flagged."""

    if re.fullmatch(r"[A-D][t4]", text):
        return text[0] + "+"

    if re.fullmatch(r"([A-DF])\1", text, re.IGNORECASE):
        return text[0].upper()

    return None


def _repair_course(course: str) -> str:
    """A trailing numeral read as lowercase L or a pipe ("Algebra Il", "Spanish l") is I or II."""

    match = re.fullmatch(r"(.*\S)\s+([Il|]{1,3})", course)

    if match and match[2] != "I" * len(match[2]):
        return f"{match[1]} {'I' * len(match[2])}"

    return course


def _row_from_cells(cells: list[Cell], page: int) -> Row | None:
    texts = [cell.text.strip() for cell in cells if cell.text.strip()]

    if not texts or all(t.lower() in HEADER_WORDS for t in texts):
        return None

    course_cell = next(
        (c for c in cells if re.search(r"[A-Za-z]{3,}", c.text) and not GRADE_RE.match(c.text.strip())),
        None,
    )

    if course_cell is None:
        return None

    course = course_cell.text.strip()
    course_fixed = _repair_course(course)

    if any(word in course.lower() for word in SKIP_WORDS):
        return None

    reasons: list[str] = []

    if course_fixed != course:
        course = course_fixed
        reasons.append("course name looked odd and was corrected, please check")

    grade = None
    credit = None
    grade_conf = None
    others = [c for c in cells if c is not course_cell]

    repaired = False

    for cell in others:
        text = cell.text.strip()

        if grade is None and GRADE_RE.match(text):
            grade, grade_conf = text, cell.confidence
        elif grade is None and _repair_grade(text):
            grade, grade_conf, repaired = _repair_grade(text), cell.confidence, True
        elif credit is None and CREDIT_RE.match(text):
            credit = float(text)

    if repaired:
        reasons.append("grade looked odd and was corrected, please check")

    if grade is None:
        reasons.append("grade not readable")

        # A misread cell (for example "on" for a grade) is not repaired.
        if any(c.text.strip() for c in others if not CREDIT_RE.match(c.text.strip())):
            reasons.append("odd value where the grade should be")
    elif grade_conf is not None and grade_conf < LOW_CELL_CONFIDENCE:
        reasons.append("grade read with low confidence")
    elif grade_conf is None:
        reasons.append("grade confidence unknown")

    if credit is not None and credit not in VALID_CREDITS:
        reasons.append("unusual credit value")

    if course_cell.confidence is not None and course_cell.confidence < LOW_CELL_CONFIDENCE:
        reasons.append("course name read with low confidence")

    return Row(
        course=course,
        grade=grade,
        credit=credit,
        page=page,
        needs_review=bool(reasons),
        reasons=reasons,
    )


TEXT_ROW_RE = re.compile(
    r"(?P<course>[A-Z][A-Za-z0-9&'.-]*(?: [A-Za-z0-9&'.-]+){0,5}?)\s+"
    r"(?P<grade>[A-D][+-]?|F)\s+(?P<credit>\d(?:\.\d{1,2})?)(?=\s|$)"
)


def _rows_from_text(text: str, page: int) -> list[Row]:
    """Fallback when no table was found: rows run together in one paragraph."""

    flat = " ".join(text.split())
    flat = re.sub(r"\bCourse Grade Credits?\b", " ", flat)
    rows = []

    for match in TEXT_ROW_RE.finditer(flat):
        course = match["course"].strip()

        if any(word in course.lower() for word in SKIP_WORDS):
            continue

        # Text has no per-word confidence, so every such row is checked.
        rows.append(
            Row(
                course=course,
                grade=match["grade"],
                credit=float(match["credit"]),
                page=page,
                needs_review=True,
                reasons=["read from plain text, please check"],
            )
        )

    return rows


def structure_transcript(parsed: ParsedDocument) -> TranscriptResult:
    confidences = [page.confidence for page in parsed.pages]
    rows: list[Row] = []
    row_page_confidences: list[float] = []

    for page in parsed.pages:
        page_rows: list[Row] = []

        for table in page.tables:
            for cells in table:
                row = _row_from_cells(cells, page.number)

                if row:
                    page_rows.append(row)

        if not page_rows:
            page_rows = _rows_from_text(page.text, page.number)

        if page.confidence < LOW_PAGE_CONFIDENCE:
            for row in page_rows:
                row.needs_review = True
                row.reasons.append("page is blurry or faint")

        if page_rows:
            row_page_confidences.append(page.confidence)

        rows.extend(page_rows)

    # If most rows have credits, a missing one is worth a look.
    with_credit = sum(1 for row in rows if row.credit is not None)

    if rows and with_credit / len(rows) >= 0.6:
        for row in rows:
            if row.credit is None:
                row.needs_review = True
                row.reasons.append("credit missing")

    # A nearly empty last page says nothing about the pages that hold the grades.
    if (
        not row_page_confidences
        or min(row_page_confidences) < UNCLEAR_PAGE_CONFIDENCE
        or len(rows) < MIN_ROWS
    ):
        return TranscriptResult("unclear", [], CLEAR_SCAN_MESSAGE, confidences)

    flagged = sum(1 for row in rows if row.needs_review)
    message = (
        "We read your transcript. Please check each course and grade before we use them."
        if flagged == 0
        else f"We read your transcript. {flagged} line{'s' if flagged != 1 else ''} "
        "may be off, so please check those first."
    )

    return TranscriptResult("review" if flagged else "ok", rows, message, confidences)


RESUME_HEADINGS = {
    "skills": "Skills",
    "activities": "Activities",
    "clubs": "Activities",
    "awards": "Awards",
    "honors": "Awards",
    "experience": "Experience",
    "work experience": "Experience",
    "volunteering": "Volunteering",
    "projects": "Projects",
    "education": "Education",
}


def structure_resume(parsed: ParsedDocument) -> ResumeResult:
    confidences = [page.confidence for page in parsed.pages]

    if not confidences or min(confidences) < UNCLEAR_PAGE_CONFIDENCE:
        return ResumeResult("unclear", {}, CLEAR_SCAN_MESSAGE, confidences)

    sections: dict[str, list[dict]] = {}
    current = None

    for page in parsed.pages:
        low = page.confidence < LOW_PAGE_CONFIDENCE

        for line in page.text.splitlines():
            clean = line.strip()
            key = clean.rstrip(":").strip().lower()

            if key in RESUME_HEADINGS:
                current = RESUME_HEADINGS[key]
                sections.setdefault(current, [])
            elif current and clean:
                item = re.sub(r"^[-*•·]\s*", "", clean)

                if item:
                    sections[current].append({"text": item, "needs_review": low})

    if not sections:
        return ResumeResult("unclear", {}, CLEAR_SCAN_MESSAGE, confidences)

    return ResumeResult(
        "review" if any(i["needs_review"] for v in sections.values() for i in v) else "ok",
        sections,
        "We read your resume. Please check it looks right.",
        confidences,
    )


def fact_values(rows: list[Row]) -> list[tuple[str, bool]]:
    """Fact text for the review screen: ('Algebra II: B+ (1.0 credit)', needs_review)."""

    values = []

    for row in rows:
        text = f"{row.course}: {row.grade or 'grade unclear'}"

        if row.credit is not None:
            text += f" ({row.credit:g} credit)"

        values.append((text, row.needs_review or row.grade is None))

    return values

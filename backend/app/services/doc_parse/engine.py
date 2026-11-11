"""
Local document parser: Docling for layout and tables, Tesseract for text.

Scans are turned into text on this machine only. Nothing here talks to the
network: the layout and table models are read from disk (see
download_models.py), remote services are switched off, and Tesseract is the
system binary. The chat model never sees a page image.

Confidence is measured separately from Docling: each page image is also read
by Tesseract in TSV mode, and word confidences give a score for the page and
for every table cell. A wrong-but-confident read cannot be caught this way,
which is why the student confirms grades afterwards.
"""

import io
import logging
import re
import statistics
import subprocess
import tempfile
import threading
from pathlib import Path

from app.services.doc_parse import settings
from app.services.doc_parse.types import Cell, ParsedDocument, ParsedPage

logger = logging.getLogger("cie.doc_parse")

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
MAX_PAGES = 6
MAX_FILE_BYTES = 8 * 1024 * 1024
# The shared converter is not thread safe; a thread lock survives task cancellation.
_PARSE_LOCK = threading.Lock()
# Page images are rendered at this multiple of the page size.
IMAGE_SCALE = 2.0

_converter = None
_lock = threading.Lock()


class ParserUnavailable(RuntimeError):
    """The local models are not on disk; run download_models first."""


def _build_converter():
    settings.force_offline()

    models = settings.models_dir()

    if not models.exists():
        raise ParserUnavailable(
            "The document models are missing. An admin needs to run "
            "'python -m app.services.doc_parse.download_models' once."
        )

    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        OcrMode,
        PdfPipelineOptions,
        TesseractCliOcrOptions,
    )
    from docling.document_converter import (
        DocumentConverter,
        ImageFormatOption,
        PdfFormatOption,
    )

    options = PdfPipelineOptions(
        artifacts_path=str(models),
        enable_remote_services=False,
        do_ocr=True,
        do_table_structure=True,
        generate_page_images=True,
        images_scale=IMAGE_SCALE,
        # Always OCR the page image: a faxed PDF often has no usable text layer.
        ocr_options=TesseractCliOcrOptions(
            lang=settings.TESSERACT_LANGS,
            tesseract_cmd=settings.TESSERACT_CMD,
            mode=OcrMode.FULL_PAGE,
        ),
    )

    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=options),
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=options),
        }
    )


def get_converter():
    global _converter

    with _lock:
        if _converter is None:
            _converter = _build_converter()

        return _converter


def models_available() -> bool:
    return settings.models_dir().exists()


def _tsv(image, psm: str = "3", whitelist: str = "") -> list[tuple]:
    """(left, top, width, height, confidence 0..1, text) per word Tesseract reads."""

    buffer = io.BytesIO()
    image.convert("L").save(buffer, format="PNG")

    command = [settings.TESSERACT_CMD, "stdin", "stdout", "-l", "eng", "--psm", psm]

    if whitelist:
        command += ["-c", f"tessedit_char_whitelist={whitelist}"]

    # Fixed argv to the configured local Tesseract binary; the image goes in on stdin, never in the arguments.
    result = subprocess.run(  # noqa: S603
        [*command, "tsv"],
        input=buffer.getvalue(),
        capture_output=True,
        timeout=120,
        check=False,
        env={"OMP_THREAD_LIMIT": "1", "PATH": "/usr/bin:/bin"},
    )

    words = []

    for line in result.stdout.decode("utf-8", "replace").splitlines()[1:]:
        parts = line.split("\t")

        if len(parts) < 12 or parts[0] != "5" or not parts[11].strip():
            continue

        try:
            left, top, width, height = (float(value) for value in parts[6:10])
            confidence = float(parts[10])
        except ValueError:
            continue

        if confidence < 0:
            continue

        words.append((left, top, width, height, confidence / 100, parts[11].strip()))

    return words


def _word_boxes(image) -> list[tuple[float, float, float, str]]:
    """(center_x, center_y, confidence 0..1, text) for each word Tesseract reads."""

    return [(l + w / 2, t + h / 2, c, text) for l, t, w, h, c, text in _tsv(image)]  # noqa: E741


GRADE_CHARS = "ABCDFPNWI+-"


def _without_lines(crop):
    """
    Paint over table rules, keeping letters. Works on connected marks: a mark
    that is long and thin (a rule) is removed; a letter stem that is joined to
    its bowls is part of a wider mark and is kept.
    """

    import cv2
    import numpy as np
    from PIL import Image

    gray = np.asarray(crop, dtype=np.uint8).copy()
    height, width = gray.shape
    dark = (gray < 140).astype(np.uint8)
    wipe = np.zeros_like(dark)

    # Rules run edge to edge; a letter stem never does, so a kernel almost as
    # long as the crop finds rules even where they join into a cross.
    for size in ((max(int(width * 0.9), 3), 1), (1, max(int(height * 0.9), 3))):
        wipe |= cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, size))

    wipe = cv2.dilate(wipe, np.ones((5, 5), np.uint8))
    gray[wipe > 0] = 255
    dark = (gray < 140).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)

    for index in range(1, count):
        w, h = stats[index, cv2.CC_STAT_WIDTH], stats[index, cv2.CC_STAT_HEIGHT]
        tall_rule = h >= height * 0.8 and w <= max(6, h * 0.25)
        long_rule = w >= width * 0.8 and h <= max(6, w * 0.25)

        if tall_rule or long_rule:
            mask = cv2.dilate((labels == index).astype(np.uint8), np.ones((5, 5), np.uint8))
            gray[mask > 0] = 255

    return Image.fromarray(gray)


def _reread_grade(image, bbox, scale: float) -> tuple[str, float] | None:
    """
    Read one grade cell again on its own: cropped, enlarged and limited to
    grade characters. A faint "+" or "-" is often lost in a whole-page read.
    """

    from PIL import Image, ImageOps

    # A little outside the cell so a thin "-" is not clipped; ruled lines
    # are wiped below so they are not read as letters.
    pad = 4
    box = (
        max(int(bbox.l * scale) - pad, 0),
        max(int(bbox.t * scale) - pad, 0),
        min(int(bbox.r * scale) + pad, image.width),
        min(int(bbox.b * scale) + pad, image.height),
    )

    if box[2] - box[0] < 4 or box[3] - box[1] < 4:
        return None

    base = _without_lines(ImageOps.autocontrast(image.convert("L").crop(box)))
    valid = re.compile(r"^(?:[A-D][+-]?|F|P|NP|CR|NC|I|W|WP)$")
    reads: list[tuple[str, float]] = []

    # Several independent reads (two enlargements, line and word modes, with
    # and without a character limit); the answer is the one most agree on.
    for factor in (4, 6):
        crop = base.resize((base.width * factor, base.height * factor), Image.LANCZOS)
        crop = ImageOps.expand(crop, border=40, fill=255)

        for psm, whitelist in (("7", GRADE_CHARS), ("8", GRADE_CHARS), ("7", "")):
            word = _best_word(_tsv(crop, psm=psm, whitelist=whitelist))

            if word:
                text = re.sub(r"[^A-Za-z+-]", "", word[0])

                if text:
                    reads.append((text, word[1]))

    if not reads:
        return None

    good = [r for r in reads if valid.match(r[0])]

    if not good:
        # Something is there but it is not a grade: keep it, low confidence.
        return reads[0][0], min(reads[0][1], 0.3)

    votes: dict[str, list[float]] = {}

    for text, conf in good:
        votes.setdefault(text, []).append(conf)

    text = max(votes, key=lambda t: (len(votes[t]), max(votes[t])))
    conf = max(votes[text])

    # Any disagreement (another grade, or a stray mark next to it, such as
    # "A" and "Ax" when a faint "+" was lost) means a person should check.
    if len(good) != len(reads) or len(votes) > 1 or len(votes[text]) < len(reads):
        conf = min(conf, 0.5)

    return text, conf


def _best_word(words):
    if not words:
        return None

    best = max(words, key=lambda w: w[4])
    return best[5], best[4]


def _deskew(image):
    """Straighten a page by testing small angles and keeping the sharpest text rows."""

    import numpy as np
    from PIL import Image

    gray = image.convert("L")
    small = gray.resize((600, max(int(600 * gray.height / gray.width), 1)))
    dark = 255 - np.asarray(small, dtype=np.float32)
    best_angle, best_score = 0.0, -1.0

    for step in range(-24, 25):
        angle = step * 0.25
        rotated = np.asarray(Image.fromarray(dark.astype(np.uint8)).rotate(angle, fillcolor=0), dtype=np.float32)
        score = float(np.var(rotated.sum(axis=1)))

        if score > best_score:
            best_angle, best_score = angle, score

    if abs(best_angle) < 0.2:
        return gray

    return gray.rotate(best_angle, resample=Image.BICUBIC, fillcolor=255)


def _fallback_rows(image) -> list[list[Cell]]:
    """
    When Docling finds no table (common in photos without grid lines), rebuild
    rows from the words themselves: straighten the page, group words that sit
    on one line, and split a line into cells at wide gaps.
    """

    words = _tsv(_deskew(image), psm="4")

    if not words:
        return []

    height = statistics.median(w[3] for w in words)
    words.sort(key=lambda w: w[1] + w[3] / 2)
    lines: list[list] = []

    for word in words:
        center = word[1] + word[3] / 2

        if lines and abs(center - lines[-1][0]) <= height * 0.6:
            lines[-1][1].append(word)
            lines[-1][0] = sum(w[1] + w[3] / 2 for w in lines[-1][1]) / len(lines[-1][1])
        else:
            lines.append([center, [word]])

    rows = []

    for _center, line in lines:
        line.sort(key=lambda w: w[0])
        cells: list[list] = []

        for word in line:
            if cells and word[0] - (cells[-1][-1][0] + cells[-1][-1][2]) <= height * 1.5:
                cells[-1].append(word)
            else:
                cells.append([word])

        rows.append(
            [
                Cell(" ".join(w[5] for w in group), sum(w[4] for w in group) / len(group))
                for group in cells
            ]
        )

    return rows


def _cell_confidence(words, bbox, scale: float) -> float | None:
    values = [
        confidence
        for x, y, confidence, _text in words
        if bbox.l * scale <= x <= bbox.r * scale and bbox.t * scale <= y <= bbox.b * scale
    ]

    return sum(values) / len(values) if values else None


def _cell_text(words, bbox, scale: float) -> str:
    """Words from the whole-page read that sit in this cell (a looser window than the cell)."""

    pad = (bbox.b - bbox.t) * 0.3
    found = [
        (x, text)
        for x, y, _confidence, text in words
        if bbox.l * scale <= x <= bbox.r * scale
        and (bbox.t - pad) * scale <= y <= (bbox.b + pad) * scale
    ]

    return " ".join(text for _x, text in sorted(found))


def _clean_cell(text: str) -> str:
    """Remove table-border pipes; a pipe after a word is the letter I (kept as "l" so it is repaired and flagged)."""

    text = re.sub(r"(?<=\w)\s*\|+\s*$", " l", text.strip())

    return " ".join(text.replace("|", " ").split())


def _grade_column(table) -> int | None:
    """The column that holds grades: under a "Grade" heading, else mostly short grade-like cells."""

    counts: dict[int, int] = {}

    for cell in table.data.table_cells:
        text = _clean_cell(cell.text or "")

        if text.lower() == "grade":
            return cell.start_col_offset_idx

        if re.fullmatch(r"[A-DFP][+\-tc]?", text):
            counts[cell.start_col_offset_idx] = counts.get(cell.start_col_offset_idx, 0) + 1

    return max(counts, key=counts.get) if counts else None


def _top_left(bbox, page_height: float):
    if bbox is not None and bbox.coord_origin.name != "TOPLEFT":
        return bbox.to_top_left_origin(page_height=page_height)

    return bbox


def _grade_span(table, grade_col: int, page_height: float) -> tuple[float, float] | None:
    """Left and right edge of the grade column: the heading's width, else the typical grade cell."""

    heading, singles = None, []

    for cell in table.data.table_cells:
        if cell.start_col_offset_idx != grade_col or cell.bbox is None:
            continue

        bbox = _top_left(cell.bbox, page_height)

        if _clean_cell(cell.text or "").lower() == "grade":
            heading = bbox
        elif cell.end_row_offset_idx - cell.start_row_offset_idx <= 1:
            singles.append(bbox)

    if heading is not None:
        return heading.l, heading.r

    if singles:
        return statistics.median(b.l for b in singles), statistics.median(b.r for b in singles)

    return None


def _grade_for_row(image, words, bbox, scale: float, first: str, first_conf: float | None):
    """Settle one grade cell from its first read and the cropped re-reads."""

    again = _reread_grade(image, bbox, scale)

    if again is None and not first:
        # The crop read nothing: use what the whole-page read saw here.
        seen = _cell_text(words, bbox, scale)
        again = (seen, 0.4) if seen else None

    if again is None:
        return first, first_conf

    new_text, new_conf = again
    first_ok = bool(re.match(r"^(?:[A-D][+-]?|F|P|NP|CR|NC|I|W|WP)$", first))

    # Keep a confident first read; the re-read only fills in or fixes a weaker one.
    if not first_ok or first_conf is None or new_conf > first_conf:
        return new_text, new_conf

    if new_text != first:
        return first, min(first_conf, 0.5)

    return first, first_conf


def _table_rows(table, words, scale: float, page_height: float, image=None) -> list[list[Cell]]:
    """
    Rows of cells. Docling's grade cells are unreliable on scans without
    ruled lines (they come back merged or missing), so each grade is re-read
    from a crop built from the course cell's row and the grade column's span.
    """

    rows = []
    grade_col = _grade_column(table) if image is not None else None
    span = _grade_span(table, grade_col, page_height) if grade_col is not None else None

    for grid_row in table.data.grid:
        seen = set()
        cells = []
        course_box = None
        have_grade = False

        for cell in grid_row:
            key = (cell.start_col_offset_idx, cell.end_col_offset_idx, cell.start_row_offset_idx)

            if key in seen:
                continue

            seen.add(key)
            text = _clean_cell(cell.text or "")
            bbox = _top_left(cell.bbox, page_height)
            confidence = _cell_confidence(words, bbox, scale) if bbox is not None else None

            if cell.start_col_offset_idx == 0 and bbox is not None and course_box is None:
                course_box = bbox

            if grade_col is not None and cell.start_col_offset_idx == grade_col and text.lower() != "grade":
                have_grade = True

                if cell.end_row_offset_idx - cell.start_row_offset_idx > 1:
                    text, confidence = "", None  # a merged cell holds several rows: not this row's grade

                text, confidence = _row_grade(
                    image, words, grade_col, span, course_box, bbox, scale, text, confidence, page_height
                )

            if text:
                cells.append(Cell(text=text, confidence=confidence))

        if grade_col is not None and not have_grade and course_box is not None and span is not None:
            text, confidence = _row_grade(
                image, words, grade_col, span, course_box, None, scale, "", None, page_height
            )

            if text:
                cells.append(Cell(text=text, confidence=confidence))

        if cells:
            rows.append(cells)

    return rows


def _row_grade(image, words, grade_col, span, course_box, cell_box, scale, text, confidence, page_height):
    """Re-read a row's grade from the course row's height and the grade column's width."""

    from docling_core.types.doc import BoundingBox, CoordOrigin

    if span is not None and course_box is not None:
        height = course_box.b - course_box.t
        box = BoundingBox(
            l=span[0] - 2, r=span[1] + 2, t=course_box.t - height * 0.1, b=course_box.b + height * 0.1,
            coord_origin=CoordOrigin.TOPLEFT,
        )
    elif cell_box is not None:
        box = cell_box
    else:
        return text, confidence

    return _grade_for_row(image, words, box, scale, text, confidence)


# Phone photos and small scans are brought to about this width (pixels) before layout analysis.
TARGET_IMAGE_WIDTH = 1700
MAX_IMAGE_SIDE = 4400
MAX_SOURCE_PIXELS = 25_000_000


def _prepare_image(path: Path, workdir: Path) -> Path:
    """
    Straighten and enlarge an image upload before layout analysis: a tilted or
    small page breaks table detection. Written to a private temp folder that
    is removed afterwards; nothing leaves this machine.
    """

    from PIL import Image, ImageOps

    with Image.open(path) as source:
        if source.width * source.height > MAX_SOURCE_PIXELS:
            return path

        gray = ImageOps.autocontrast(ImageOps.exif_transpose(source).convert("L"))

    gray = _deskew(gray)
    factor = min(max(TARGET_IMAGE_WIDTH / gray.width, 1.0), MAX_IMAGE_SIDE / max(gray.size))

    if factor > 1.01:
        gray = gray.resize((int(gray.width * factor), int(gray.height * factor)), Image.LANCZOS)

    prepared = workdir / "page.png"
    # dpi makes the page size in points predictable for the layout step.
    gray.save(prepared, dpi=(200, 200))

    return prepared


def parse_file(path: Path) -> ParsedDocument:
    """
    Parse a scanned PDF or an image into pages of text, with tables as rows
    and a confidence for each page. Blocking and slow (seconds per page):
    call from a worker thread.
    """

    from docling_core.types.doc import DocItemLabel, TableItem

    with tempfile.TemporaryDirectory(prefix="cie_scan_") as workdir, _PARSE_LOCK:
        source = _prepare_image(path, Path(workdir)) if path.suffix.lower() in IMAGE_SUFFIXES else path
        result = get_converter().convert(
            str(source), raises_on_error=False, max_num_pages=MAX_PAGES,
            max_file_size=MAX_FILE_BYTES, page_range=(1, MAX_PAGES),
        )
    document = result.document
    pages: list[ParsedPage] = []

    by_number = {page.page_no: page for page in result.pages}

    for page_no in sorted(by_number)[:MAX_PAGES]:
        page = by_number[page_no]
        image = page.image
        words = _word_boxes(image) if image is not None else []
        page_size = document.pages[page_no].size
        scale = (image.width / page_size.width) if image is not None and page_size.width else 1.0

        lines: list[str] = []
        tables: list[list[list[Cell]]] = []

        for item, _level in document.iterate_items(page_no=page_no):
            if isinstance(item, TableItem):
                rows = _table_rows(item, words, scale, page_size.height, image)
                tables.append(rows)
                lines.extend(" | ".join(cell.text for cell in row) for row in rows)
            elif getattr(item, "label", None) != DocItemLabel.PICTURE:
                text = " ".join((getattr(item, "text", "") or "").split())

                if text:
                    lines.append(text)

        if not any(tables) and image is not None:
            rebuilt = _fallback_rows(image)

            if rebuilt:
                tables.append(rebuilt)
                lines.extend(" | ".join(cell.text for cell in row) for row in rebuilt)

        # Median, so stray marks from table lines do not drag a clean page down.
        confidence = statistics.median(w[2] for w in words) if words else 0.0
        pages.append(
            ParsedPage(number=page_no, text="\n".join(lines), tables=tables, confidence=round(confidence, 3))
        )

    # Counts only. Never log what the document says.
    logger.info("Parsed %d page(s) with the local parser", len(pages))

    return ParsedDocument(pages=pages)

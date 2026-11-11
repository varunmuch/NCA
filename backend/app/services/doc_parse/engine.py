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
    """Paint over long horizontal and vertical rules (table borders)."""

    import cv2
    import numpy as np
    from PIL import Image

    gray = np.asarray(crop, dtype=np.uint8).copy()
    dark = (gray < 140).astype(np.uint8)
    height, width = dark.shape
    mask = np.zeros_like(dark)

    for size in ((max(int(width * 0.6), 3), 1), (1, max(int(height * 0.6), 3))):
        mask |= cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, size))

    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8))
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

    crop = _without_lines(ImageOps.autocontrast(image.convert("L").crop(box)))
    crop = crop.resize((crop.width * 4, crop.height * 4), Image.LANCZOS)
    crop = ImageOps.expand(crop, border=40, fill=255)
    limited = _best_word(_tsv(crop, psm="7", whitelist=GRADE_CHARS))
    free = _best_word(_tsv(crop, psm="7"))
    valid = re.compile(r"^(?:[A-D][+-]?|F|P|NP|CR|NC|I|W|WP)$")

    def clean(read):
        return (re.sub(r"[^A-Za-z+-]", "", read[0]), read[1]) if read else None

    limited, free = clean(limited), clean(free)
    reads = [r for r in (limited, free) if r and valid.match(r[0])]

    if not reads:
        # Something is there but it is not a grade: keep it, low confidence.
        odd = limited or free
        return (odd[0], min(odd[1], 0.3)) if odd and odd[0] else None

    text, conf = max(reads, key=lambda r: r[1])

    # The two reads must agree. A bare letter next to a read with a stray
    # mark ("A" and "Ax") usually means a faint "+" or "-" was lost.
    for other in (limited, free):
        if other and other[0] != text:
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


def _table_rows(table, words, scale: float, page_height: float, image=None) -> list[list[Cell]]:
    rows = []
    grade_col = _grade_column(table) if image is not None else None

    for grid_row in table.data.grid:
        seen = set()
        cells = []

        for cell in grid_row:
            key = (cell.start_col_offset_idx, cell.end_col_offset_idx, cell.start_row_offset_idx)

            if key in seen:
                continue

            seen.add(key)
            text = _clean_cell(cell.text or "")
            bbox = cell.bbox
            confidence = None

            if bbox is not None:
                if bbox.coord_origin.name != "TOPLEFT":
                    bbox = bbox.to_top_left_origin(page_height=page_height)
                confidence = _cell_confidence(words, bbox, scale)

            if (
                grade_col is not None
                and bbox is not None
                and cell.start_col_offset_idx == grade_col
                and text.lower() != "grade"
            ):
                again = _reread_grade(image, bbox, scale)

                if again is None and not text:
                    # The crop read nothing: use what the whole-page read saw here.
                    seen = _cell_text(words, bbox, scale)
                    again = (seen, 0.4) if seen else None

                if again is not None:
                    new_text, new_conf = again
                    first_ok = bool(re.match(r"^(?:[A-D][+-]?|F|P|NP|CR|NC|I|W|WP)$", text))

                    # Keep a confident first read; the re-read only fills in or fixes a weaker one.
                    if not first_ok or confidence is None or new_conf > confidence:
                        text = new_text
                        confidence = new_conf
                    elif new_text != text:
                        confidence = min(confidence, 0.5)

            if not text:
                continue

            cells.append(Cell(text=text, confidence=confidence))

        if cells:
            rows.append(cells)

    return rows


def parse_file(path: Path) -> ParsedDocument:
    """
    Parse a scanned PDF or an image into pages of text, with tables as rows
    and a confidence for each page. Blocking and slow (seconds per page):
    call from a worker thread.
    """

    from docling_core.types.doc import DocItemLabel, TableItem

    with _PARSE_LOCK:
        result = get_converter().convert(
            str(path), raises_on_error=False, max_num_pages=MAX_PAGES,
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

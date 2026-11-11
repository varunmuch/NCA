"""
Make synthetic scanned transcripts and resumes with KNOWN contents.

Everything here is invented: fake students, a fake school, fake grades.
No real student record is ever used. Each scan gets a ground-truth JSON
beside it, so parser accuracy is measured without real data.

    cd backend && .venv/bin/python -m scripts.make_scan_fixtures [--out DIR] [--seed N]

Noise levels run from a clean print to a poor fax, and a few deliberately
bad scans (marked "expect": "unreadable") should be rejected or flagged.
"""

import argparse
import json
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "scans"

FONT_DIR = Path("/usr/share/fonts/truetype")
FONTS = {
    "sans": FONT_DIR / "liberation" / "LiberationSans-Regular.ttf",
    "sans_bold": FONT_DIR / "liberation" / "LiberationSans-Bold.ttf",
    "serif": FONT_DIR / "liberation" / "LiberationSerif-Regular.ttf",
    "serif_bold": FONT_DIR / "liberation" / "LiberationSerif-Bold.ttf",
    "mono": FONT_DIR / "dejavu" / "DejaVuSansMono.ttf",
}

SCHOOL = "Maple Ridge Demo High School"
FIRST = ["Ava", "Noah", "Maya", "Liam", "Zoe", "Eli", "Ivy", "Omar", "Nina", "Theo", "Priya", "Jack"]
LAST = ["Testerson", "Examplo", "Sample", "Fakeman", "Demoso", "Mockwell", "Placeholder", "Notreal"]

COURSES = [
    ("English 9", 1.0), ("English 10 Honors", 1.0), ("Algebra I", 1.0), ("Geometry", 1.0),
    ("Algebra II", 1.0), ("Pre-Calculus", 1.0), ("AP Calculus AB", 1.0), ("Biology", 1.0),
    ("Chemistry", 1.0), ("Physics", 1.0), ("Environmental Science", 1.0),
    ("World History", 1.0), ("US History", 1.0), ("Government", 0.5), ("Economics", 0.5),
    ("Spanish I", 1.0), ("Spanish II", 1.0), ("Art I", 0.5), ("Band", 1.0), ("Health", 0.5),
    ("Physical Education", 0.5), ("Computer Science Principles", 1.0), ("Statistics", 1.0),
    ("Journalism", 0.5), ("Woodworking", 0.5), ("Digital Photography", 0.5),
]
GRADES = ["A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D", "F"]
GRADE_WEIGHTS = [20, 12, 14, 18, 9, 8, 8, 4, 4, 3]

# name: (skew degrees, noise sigma, blur radius, faxed, scale)
PROFILES = {
    "clean": (0.0, 2, 0.0, False, 1.0),
    "light": (1.0, 8, 0.4, False, 0.9),
    "medium": (2.0, 16, 0.7, False, 0.8),
    "fax": (1.5, 14, 0.6, True, 0.75),
    "rough_fax": (2.5, 22, 0.9, True, 0.7),
    "bad_blur": (3.0, 40, 3.2, True, 0.35),
    "bad_dark": (4.0, 60, 2.5, True, 0.3),
}
BAD = {"bad_blur", "bad_dark"}


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS[name]), size)


def _make_transcript(rng: random.Random) -> dict:
    count = rng.randint(8, 16)
    chosen = rng.sample(COURSES, count)
    terms = ["Fall 2024", "Spring 2025"]
    rows = []

    for index, (course, credit) in enumerate(chosen):
        grade = rng.choices(GRADES, GRADE_WEIGHTS)[0]
        rows.append(
            {
                "course": course,
                "grade": grade,
                "credit": credit,
                "term": terms[0] if index < count // 2 else terms[1],
            }
        )

    return {
        "kind": "transcript",
        "school": SCHOOL,
        "student": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        "rows": rows,
    }


def _make_resume(rng: random.Random) -> dict:
    return {
        "kind": "resume",
        "school": SCHOOL,
        "student": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        "sections": {
            "Skills": rng.sample(
                ["Python basics", "Spanish conversation", "Public speaking", "Spreadsheets", "Drawing", "First aid"], 3
            ),
            "Activities": rng.sample(
                ["Robotics Club", "Soccer Team", "Student Council", "Choir", "Chess Club"], 3
            ),
            "Awards": ["Honor Roll 2024", "Science Fair Finalist"],
        },
    }


def _render_transcript(truth: dict, rng: random.Random, grid: bool, font_name: str) -> list[Image.Image]:
    """Letter page at 200 dpi (1700x2200); long transcripts spill to page 2."""

    rows = truth["rows"]
    per_page = 14
    pages = []

    for start in range(0, len(rows), per_page):
        image = Image.new("L", (1700, 2200), 255)
        draw = ImageDraw.Draw(image)
        bold = _font(font_name + "_bold" if font_name != "mono" else "sans_bold", 54)
        body = _font(font_name, 40)
        y = 150
        draw.text((150, y), truth["school"], font=bold, fill=0)
        y += 90
        draw.text((150, y), "OFFICIAL TRANSCRIPT (DEMO)", font=body, fill=0)
        y += 70
        draw.text((150, y), f"Student: {truth['student']}", font=body, fill=0)
        y += 120

        columns = [150, 1000, 1200]
        draw.text((columns[0], y), "Course", font=body, fill=0)
        draw.text((columns[1], y), "Grade", font=body, fill=0)
        draw.text((columns[2], y), "Credit", font=body, fill=0)
        top = y - 15
        y += 70
        height = 90
        chunk = rows[start : start + per_page]

        for item in chunk:
            draw.text((columns[0], y), item["course"], font=body, fill=0)
            draw.text((columns[1] + 20, y), item["grade"], font=body, fill=0)
            draw.text((columns[2] + 20, y), f"{item['credit']:.1f}", font=body, fill=0)
            y += height

        if grid:
            left, right = columns[0] - 30, 1450
            line_ys = [top + 75 + height * i for i in range(len(chunk) + 1)]
            line_ys.insert(0, top)
            for line_y in line_ys:
                draw.line([(left, line_y), (right, line_y)], fill=0, width=3)
            for x in (left, columns[1] - 30, columns[2] - 30, right):
                draw.line([(x, top), (x, line_ys[-1])], fill=0, width=3)

        draw.text((150, 2050), f"Page {len(pages) + 1}", font=_font("sans", 30), fill=0)
        pages.append(image)

    return pages


def _render_resume(truth: dict, font_name: str) -> list[Image.Image]:
    image = Image.new("L", (1700, 2200), 255)
    draw = ImageDraw.Draw(image)
    head = _font(font_name + "_bold" if font_name != "mono" else "sans_bold", 60)
    sub = _font(font_name + "_bold" if font_name != "mono" else "sans_bold", 44)
    body = _font(font_name, 40)
    y = 150
    draw.text((150, y), truth["student"], font=head, fill=0)
    y += 90
    draw.text((150, y), truth["school"], font=body, fill=0)
    y += 120

    for section, items in truth["sections"].items():
        draw.text((150, y), section.upper(), font=sub, fill=0)
        y += 75
        for item in items:
            draw.text((190, y), f"- {item}", font=body, fill=0)
            y += 62
        y += 60

    return [image]


def _degrade(image: Image.Image, profile: str, rng: random.Random, np_rng: np.random.Generator) -> Image.Image:
    skew, sigma, blur, faxed, scale = PROFILES[profile]
    angle = rng.choice([-1, 1]) * skew
    page = image.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=255)

    if scale != 1.0:
        small = page.resize((int(page.width * scale), int(page.height * scale)), Image.BILINEAR)
        page = small

    if blur:
        page = page.filter(ImageFilter.GaussianBlur(blur))

    array = np.asarray(page, dtype=np.float32)
    array = array + np_rng.normal(0, sigma, array.shape)

    if profile == "bad_dark":
        array = array * 0.45 + 60

    if faxed:
        # Streaks, then hard black-and-white like a fax machine.
        for _ in range(rng.randint(2, 5)):
            column = rng.randrange(array.shape[1])
            array[:, column : column + rng.randint(1, 2)] -= rng.randint(40, 90)
        array[:: rng.randint(40, 70), :] -= 25
        array = np.where(array < 140, 0, 255)

    return Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), mode="L")


def make_fixtures(out: Path, seed: int = 7) -> list[Path]:
    """Write the scans and their ground-truth files; returns the scan paths."""

    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)  # noqa: S311 - seeded noise for synthetic fixtures, not security
    np_rng = np.random.default_rng(seed)
    plan = []

    for profile in ("clean", "light", "medium", "fax", "rough_fax"):
        for copy in range(3):
            plan.append(("transcript", profile, copy))
    for profile in ("clean", "medium", "fax"):
        plan.append(("resume", profile, 0))
    for profile in sorted(BAD):
        plan.append(("transcript", profile, 0))
        plan.append(("transcript", profile, 1))

    written = []

    for index, (kind, profile, _copy) in enumerate(plan):
        truth = _make_transcript(rng) if kind == "transcript" else _make_resume(rng)
        font_name = rng.choice(["sans", "serif"])
        grid = rng.random() < 0.7

        pages = (
            _render_transcript(truth, rng, grid, font_name)
            if kind == "transcript"
            else _render_resume(truth, font_name)
        )
        scans = [_degrade(page, profile, rng, np_rng) for page in pages]

        name = f"{index:02d}_{kind}_{profile}"
        # Alternate PDF and image so both paths are exercised.
        if index % 3 == 2 and len(scans) == 1:
            path = out / f"{name}.png"
            scans[0].save(path)
        else:
            path = out / f"{name}.pdf"
            scans[0].convert("RGB").save(
                path, "PDF", resolution=200.0 * PROFILES[profile][4], save_all=True,
                append_images=[page.convert("RGB") for page in scans[1:]],
            )

        truth.update({"profile": profile, "expect": "unreadable" if profile in BAD else "readable", "file": path.name})
        path.with_suffix(".json").write_text(json.dumps(truth, indent=2))
        written.append(path)

    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    paths = make_fixtures(args.out, args.seed)
    print(f"Wrote {len(paths)} scans to {args.out}")


if __name__ == "__main__":
    main()

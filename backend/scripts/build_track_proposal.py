"""
Draft the NeoCity tracks proposal (never applied to app/data: CLAUDE.md rule 11).

Reads docs/sources/neocity-pathways.md (the sheet) and the existing sourced career data, and
writes harness/research/proposals/<date>-neocity-tracks.json. The `leads_to` careers are chosen
here by a fixed rule, never by a model.

    cd backend && .venv/bin/python -m scripts.build_track_proposal
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHEET = ROOT / "docs" / "sources" / "neocity-pathways.md"
OUT = ROOT / "harness" / "research" / "proposals" / "2026-11-12-neocity-tracks.json"
CATALOG = ROOT / "backend" / "app" / "data" / "neocity_courses.json"

SOURCE = "NeoCity Pathways four-year plan"
URL = "docs/sources/neocity-pathways.md"  # change to docs/sources/NeoCity_Pathways.pdf once that file is in the repo
AS_OF = "2026-11-12"
ROWS = ["pathway", "science", "english", "math", "spanish_research", "media_social"]
TRACKS = [
    ("computer-science-ai", "Computer Science / AI Pathway", "Computer Science / AI", ["Artificial Intelligence", "AI"]),
    ("engineering", "Engineering Pathway", "Engineering", []),
    ("biomedical", "Biomedical Pathway", "Biomedical", ["Biodesign"]),
]

# The sheet's wording to the catalog class ids ("AI in the World / Applications" is two classes).
CELL_IDS = {
    "AP Computer Science Principles": ["ap-computer-science-principles"],
    "AI in the World / Applications": ["ai-in-the-world", "applications-of-ai"],
    "Intermediate Programming": ["intermediate-programming"],
    "Foundations of Machine Learning": ["foundations-of-machine-learning"],
    "Chemistry 1 Honors": ["chemistry-1-honors"],
    "AP Computer Science A": ["ap-computer-science-a"],
    "AP Physics 1": ["ap-physics-1"],
    "AP Cybersecurity": ["ap-cybersecurity"],
    "AICE General Paper": ["aice-general-paper"],
    "English 10 Honors": ["english-2-honors"],
    "AP English Language": ["ap-english-language"],
    "AP English Literature": ["ap-english-literature"],
    "Geometry Honors": ["geometry-honors"],
    "Algebra 2 Honors": ["algebra-2-honors"],
    "AP Precalculus": ["ap-precalculus"],
    "AP Calculus AB": ["ap-calculus-ab-bc"],
    "Spanish 1": ["spanish-1"],
    "Spanish 2": ["spanish-2"],
    "AP Seminar": ["ap-seminar"],
    "AP Research": ["ap-research"],
    "Digital Media 1": ["digital-media-1"],
    "AP World History": ["ap-world-history"],
    "AP US History": ["ap-us-history"],
    "AP Government / AP Microeconomics": ["ap-us-government", "ap-microeconomics"],
    "Applied Engineering Technology 1": ["applied-engineering-technology-1"],
    "Applied Engineering Technology 2": ["applied-engineering-technology-2"],
    "Applied Engineering Technology 3": ["applied-engineering-technology-3"],
    "Applied Engineering Technology 4": ["applied-engineering-technology-4"],
    "AP Chemistry": ["ap-chemistry"],
    "AP Physics C: E&M": ["ap-physics-c-em"],
    "Principles of Biomedical Science": ["principles-of-biomedical-science"],
    "Human Body Systems": ["human-body-systems"],
    "Medical Interventions": ["medical-interventions"],
    "Biomedical Innovation": ["biomedical-innovation"],
    "AP Biology": ["ap-biology"],
    "AP Environmental Science": ["ap-environmental-science"],
}

_NOTE = "Listed on the NeoCity Pathways four-year plan. The school's own description has not been added yet."
NEW_COURSES = [
    {"id": "intermediate-programming", "name": "Intermediate Programming", "department": "Artificial Intelligence", "pathway": "Artificial Intelligence", "level": "Career & technical", "area": "Computer science"},
    {"id": "ap-computer-science-a", "name": "AP Computer Science A", "department": "Artificial Intelligence", "pathway": "Artificial Intelligence", "level": "AP", "area": "Computer science"},
    {"id": "ap-cybersecurity", "name": "AP Cybersecurity", "department": "Artificial Intelligence", "pathway": "Artificial Intelligence", "level": "AP", "area": "Computer science"},
    {"id": "ap-physics-c-em", "name": "AP Physics C: E&M", "department": "Science", "pathway": None, "level": "AP", "area": "Science"},
    {"id": "digital-media-1", "name": "Digital Media 1", "department": "Digital Arts", "pathway": None, "level": "Career & technical", "area": "Arts"},
]
for _course in NEW_COURSES:
    _course.update({"grades": [], "follows": [], "certifications": [], "description": _NOTE, "source": "pathways-sheet"})

# Course names the model or older plans use for the same class as the sheet's wording.
COURSE_ALIASES = {
    "English 10 Honors": "english-2-honors",
    "AP Calculus AB": "ap-calculus-ab-bc",
    "AP World History": "ap-world-history",
    "AP US History": "ap-us-history",
    "AP Government": "ap-us-government",
    "AI in the World": "ai-in-the-world",
    "AI in the World / Applications": "ai-in-the-world",
    "Applications": "applications-of-ai",
}

NOTES = [
    {"id": "math-spanish", "text": "Math and Spanish courses may vary, as some students may be advanced or may have completed Spanish courses in middle school."},
    {"id": "senior-science", "text": "Courses may vary. Counselors will place students in the science class they are best prepared for if they do not meet the minimum requirements for a course. For example, Engineering students who did not do well in AP Physics 1 may be placed in a different science elective."},
]

LEADS_RULE = (
    "A career leads to a track when its College Board ap_courses (sourced career data, mapped to catalog ids) overlap the track's "
    "signature classes: its pathway-row and science-row classes that are not on all three sheets. A class on two tracks' lists counts half. Top 5 by weighted overlap, then the share of its list that is on the track's sheet, then slug."
)


def parse_sheet() -> dict[str, dict[str, list[str]]]:
    text = SHEET.read_text(encoding="utf-8")
    out: dict[str, dict[str, list[str]]] = {}

    for heading, rows in re.findall(r"^## (.+? Pathway)\n\n(.*?)(?=\n## |\Z)", text, re.S | re.M):
        table = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in rows.splitlines() if line.startswith("|")]
        out[heading] = {line[0]: line[1:] for line in table[2:]}

    return out


def build() -> dict:
    sheet = parse_sheet()
    tracks = []

    for track_id, heading, name, aliases in TRACKS:
        labels = list(sheet[heading])
        years = {}

        for offset, grade in enumerate(("9", "10", "11", "12")):
            years[grade] = {
                row: {"text": sheet[heading][label][offset], "course_ids": CELL_IDS[sheet[heading][label][offset]]}
                for row, label in zip(ROWS, labels, strict=True)
            }

        tracks.append({"id": track_id, "name": name, "aliases": aliases, "years": years})

    signature = _signature(tracks)
    counts = {}

    for ids in signature.values():
        for course_id in ids:
            counts[course_id] = counts.get(course_id, 0) + 1

    courses = json.loads(CATALOG.read_text(encoding="utf-8"))["courses"] + NEW_COURSES

    for track in tracks:
        track["leads_to"] = _leads_to(signature[track["id"]], courses, counts, {i for y in track["years"].values() for r in y.values() for i in r["course_ids"]})

    return {
        "about": "DRAFT. Not applied: the person approves and merges new_courses into courses and tracks into neocity_courses.json (rule 11).",
        "new_courses": NEW_COURSES,
        "tracks": {
            "source": SOURCE,
            "url": URL,
            "as_of": AS_OF,
            "notes": NOTES,
            "course_aliases": COURSE_ALIASES,
            "leads_to_rule": LEADS_RULE,
            "bridges": [],
            "items": tracks,
        },
    }


def _signature(tracks: list[dict]) -> dict[str, set[str]]:
    per_track = {}

    for track in tracks:
        per_track[track["id"]] = {
            course_id
            for year in track["years"].values()
            for row in ("pathway", "science")
            for course_id in year[row]["course_ids"]
        }

    shared = set.intersection(*per_track.values())

    return {key: ids - shared for key, ids in per_track.items()}


def _leads_to(signature: set[str], courses: list[dict], shared: dict[str, int], on_sheet: set[str]) -> list[str]:
    sys.path.insert(0, str(ROOT / "backend"))
    from app.services import career_catalog

    by_name = {course["name"]: course["id"] for course in courses}
    scored = []

    for career in career_catalog.load_catalog()["careers"]:
        if career.get("variant_of"):
            continue

        ids = set()

        for name in (career_catalog.career_facts(career["slug"]) or {}).get("ap_courses") or []:
            found = by_name.get(name) or _loose(name, courses)

            if found:
                ids.add(found)

        hits = ids & signature

        if hits:
            # A class that is on two tracks' lists counts half; ties go to the career whose list fits the track best.
            weight = sum(1.0 if shared.get(course_id, 1) == 1 else 0.5 for course_id in hits)
            scored.append((-weight, -len(ids & on_sheet) / len(ids), career["slug"]))

    return [slug for *_, slug in sorted(scored)[:5]]


def _loose(name: str, courses: list[dict]) -> str | None:
    wanted = {word for word in re.findall(r"[a-z0-9]+", name.lower())}
    best = [(len(wanted ^ set(re.findall(r"[a-z0-9]+", course["name"].lower()))), course["id"]) for course in courses
            if len(wanted & set(re.findall(r"[a-z0-9]+", course["name"].lower()))) >= 2
            and (set(re.findall(r"[a-z0-9]+", course["name"].lower())) <= wanted or wanted <= set(re.findall(r"[a-z0-9]+", course["name"].lower())))]

    return min(best)[1] if best else None


if __name__ == "__main__":
    data = build()
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    for track in data["tracks"]["items"]:
        print(track["id"], track["leads_to"])

"""
The student's NeoCity track (Computer Science / AI, Engineering or Biomedical) and its four-year sheet.

The sheet sets every class for every year, so a tracked student never picks classes: every NeoCity
class the app shows them comes from here, in code, and carries the sheet's citation. The data is the
`tracks` section of neocity_courses.json, which exists only after the person approves it (CLAUDE.md
rule 11). Until then `approved()` is False, `scope()` is None and every caller keeps today's behavior.

A "scope" is the small dict the rest of the app passes around: {track, name, grade_level, year}.
`track` is None for a student who hasn't chosen one yet (tracks approved): they see the three
sheets side by side and are never given a guess.
"""

import re

from app.services import school_courses

GRADES = ["9th grade", "10th grade", "11th grade", "12th grade"]
ROW_LABELS = {
    "pathway": "Pathway",
    "science": "Science",
    "english": "English",
    "math": "Math",
    "spanish_research": "Spanish / Research",
    "media_social": "Media / Social Studies",
}


def section() -> dict | None:
    return school_courses.tracks_section()


def approved() -> bool:
    return section() is not None


def items() -> list[dict]:
    return list((section() or {}).get("items") or [])


def get(track_id: str | None) -> dict | None:
    return next((item for item in items() if item["id"] == track_id), None)


def resolve_id(value: str | None) -> str | None:
    """A track id, the school's name or an older name ("Biodesign") to the track id."""

    wanted = (value or "").strip().lower()

    if not wanted:
        return None

    for item in items():
        names = [item["id"], item["name"], *(item.get("aliases") or [])]

        if wanted in {name.lower() for name in names}:
            return item["id"]

    return None


def options() -> list[dict]:
    return [{"id": item["id"], "name": item["name"]} for item in items()]


def citation() -> dict:
    data = section() or {}

    return {"source": data.get("source", ""), "url": data.get("url", ""), "as_of": data.get("as_of", "")}


def citation_text() -> str:
    data = citation()

    return f"{data['source']}, as of {data['as_of']}"


def year_number(grade_level) -> int | None:
    """Year 1 to 4 for grade 9 to 12; anything else (or nothing) has no year."""

    match = re.search(r"\d{1,2}", str(grade_level or ""))

    if not match:
        return None

    grade = int(match.group())

    return grade - 8 if 9 <= grade <= 12 else None


def _by_id() -> dict[str, dict]:
    return {course["id"]: course for course in school_courses._data().get("courses") or []}


def _classes_of(track: dict, years: range) -> list[dict]:
    courses = _by_id()
    out = []

    for number in years:
        for row in ROW_LABELS:
            cell = ((track.get("years") or {}).get(str(8 + number)) or {}).get(row)

            for course_id in (cell or {}).get("course_ids") or []:
                if course_id in courses:
                    out.append({"year": number, "grade": GRADES[number - 1], "row": row, "id": course_id, "course": courses[course_id]["name"], "sheet_text": cell["text"]})

    return out


def scope(profile: dict | None) -> dict | None:
    """None until tracks are approved; then the student's track (None inside it when not chosen yet)."""

    if not approved():
        return None

    profile = profile or {}
    track = get(resolve_id(profile.get("track")))

    return {
        "track": track["id"] if track else None,
        "name": track["name"] if track else "",
        "grade_level": profile.get("grade_level", ""),
        "year": year_number(profile.get("grade_level")),
    }


def classes(found: dict | None) -> list[dict]:
    """The tracked student's sheet classes for this year and the years still ahead (all four if their grade is unknown)."""

    track = get((found or {}).get("track"))

    if not track:
        return []

    start = (found or {}).get("year") or 1
    seen, out = set(), []

    for item in _classes_of(track, range(start, 5)):
        if item["id"] not in seen:
            seen.add(item["id"])
            out.append({**item, "citation": citation()})

    return out


def course_names(found: dict | None) -> list[str]:
    return list(dict.fromkeys(item["course"] for item in classes(found)))


def sheet_ids(track_id: str | None) -> set[str]:
    track = get(track_id)

    return {item["id"] for item in _classes_of(track, range(1, 5))} if track else set()


def all_sheet_ids() -> set[str]:
    return set().union(*(sheet_ids(item["id"]) for item in items())) if items() else set()


def year_line(found: dict | None) -> dict | None:
    track = get((found or {}).get("track"))
    year = (found or {}).get("year")

    if not track or not year:
        return None

    cell = ((track.get("years") or {}).get(str(8 + year)) or {}).get("pathway") or {}

    return {"n": year, "of": 4, "pathway_course": cell.get("text", "")}


def notes(found: dict | None) -> list[dict]:
    """The sheet's two notes, word for word, for a tracked student."""

    if not get((found or {}).get("track")):
        return []

    applies = {"math-spanish": "math_spanish", "senior-science": "year4_science"}

    return [{"id": note["id"], "text": note["text"], "applies_to": applies.get(note["id"], ""), "citation": citation()} for note in (section() or {}).get("notes") or []]


def sheets() -> list[dict]:
    """All three sheets, each labeled with its track (for a student who hasn't chosen one)."""

    out = []

    for track in items():
        by_year = {}

        for item in _classes_of(track, range(1, 5)):
            by_year.setdefault(item["year"], []).append({"row": item["row"], "course": item["course"], "citation": citation()})

        out.append({"track": track["id"], "name": track["name"], "years": [{"year": number, "grade": GRADES[number - 1], "classes": rows} for number, rows in sorted(by_year.items())]})

    return out


def surface(profile: dict | None) -> dict:
    """What the screens need: the track, Year N of 4, the sheet notes, citation and classes. Not approved: {approved: False}."""

    found = scope(profile)

    if found is None:
        return {"approved": False}

    tracked = found["track"] is not None

    return {
        "approved": True,
        "track": found["track"],
        "name": found["name"],
        "needs_track": not tracked,
        "options": options(),
        "track_year": year_line(found),
        "sheet_notes": notes(found),
        "citation": citation(),
        "classes": classes(found) if tracked else [],
        "sheets": [] if tracked else sheets(),
    }


def _lines(names: list[str], with_description: bool) -> list[str]:
    by_name = {course["name"]: course for course in school_courses.courses()}

    return [school_courses.line(by_name[name], with_description) for name in names if name in by_name]


def catalog_text(found: dict | None, with_description: bool = False) -> str:
    """The class list the model sees. Today's whole catalog until tracks are approved; then the student's sheet, or the three sheets."""

    if found is None:
        return school_courses.catalog_text(with_description=with_description)

    extras = [course["name"] for course in school_courses.EXTRA_OPTIONS]
    outside = ["Outside-class options (sourced, optional):", *_lines(extras, with_description)]

    if found["track"]:
        track = get(found["track"])
        out = [f"Your student's NeoCity track: {track['name']}. These are their scheduled classes ({citation_text()}); no other NeoCity class applies to them."]

        for number in range(found["year"] or 1, 5):
            names = list(dict.fromkeys(item["course"] for item in _classes_of(track, range(number, number + 1))))
            out += [f"Year {number} ({GRADES[number - 1]}):", *_lines(names, with_description)]

        return "\n".join(out + outside)

    out = ["The student has not chosen a NeoCity track yet. Each track's sheet is below; never mix them and never guess their track."]

    for track in items():
        names = list(dict.fromkeys(item["course"] for item in _classes_of(track, range(1, 5))))
        out += [f"Track: {track['name']}", *_lines(names, with_description)]

    return "\n".join(out + outside)


def context_text(found: dict | None) -> str:
    """Counselor context: the track, Year N of 4, and the sheet notes (empty until tracks are approved)."""

    if found is None:
        return ""

    if not found["track"]:
        return "NeoCity track: not chosen yet. Don't guess one, and don't suggest one."

    lines = [f"NeoCity track: {found['name']} (chosen by the student; they stay in it all four years)."]
    year = year_line(found)

    if year:
        lines.append(f"Year {year['n']} of {year['of']}: {year['pathway_course']}.")

    for note in notes(found):
        if note["applies_to"] == "math_spanish" or (note["applies_to"] == "year4_science" and found["year"] == 4):
            lines.append("Note on the sheet: " + note["text"])

    lines.append(f"Source: {citation_text()}.")

    return "\n".join(lines)


def apply_to_pathway(pathway: dict, found: dict | None, *, mark_track: bool = True) -> dict:
    """Plan pathway classes come only from the student's sheet (plus sourced outside-class options)."""

    if found is None or not pathway:
        return pathway

    extras = {course["name"] for course in school_courses.EXTRA_OPTIONS}
    mark = {"track": found["track"], "track_year": year_line(found), "sheet_notes": notes(found), "citation": citation()}

    if found["track"]:
        sheet = {item["course"]: item for item in classes(found)}
        kept = []

        for item in pathway.get("courses") or []:
            entry = sheet.get(item.get("course"))

            if entry:
                kept.append({**item, "grade": entry["grade"], "citation": citation()})
            elif item.get("course") in extras:
                kept.append(item)

        kept.sort(key=lambda item: GRADES.index(item["grade"]) if item.get("grade") in GRADES else len(GRADES))
        pathway["courses"] = kept
    else:
        pathway["courses"] = [item for item in pathway.get("courses") or [] if item.get("course") in extras]
        mark["sheets"] = sheets()  # shown only on read

    if mark_track:
        # Added when a plan is read, never saved: stored plans (and staff, who read them) hold no track.
        pathway.update(mark)

    return pathway


def leads_to(found: dict | None) -> set[str] | None:
    """The careers a tracked student's track leads to (None: no filter, today's behavior)."""

    track = get((found or {}).get("track"))

    return set(track.get("leads_to") or []) if track else None


def bridges(found: dict | None) -> dict[str, dict]:
    """Out-of-track careers with an approved, sourced bridge note: {slug: {note, source, url, as_of}}. Today there are none."""

    out = {}

    for entry in (section() or {}).get("bridges") or []:
        if entry.get("track") == (found or {}).get("track") and all(entry.get(key) for key in ("slug", "note", "source", "url", "as_of")):
            out[entry["slug"]] = {key: entry[key] for key in ("note", "source", "url", "as_of")}

    return out

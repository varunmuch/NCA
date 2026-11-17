"""
Class names and track talk, checked in code (the same pattern as grounding.check_career_facts).

For a student on a NeoCity track, any NeoCity class named in a reply, plan or step that is not on
their sheet is replaced by the sheet class for the same row and year (when that can be told) or its
sentence is removed. A student with no track keeps names that are on some sheet. Math and Spanish
are the exception the sheet itself allows (they may vary): those names stay and one code-built line
says the school counselor places students in them. Sentences that suggest switching tracks or rank
tracks are removed. Outside-class options (dual enrollment, FLVS) are never touched.

This runs after grounding and never puts back anything grounding removed. It does not change
grounding.py. Until tracks are approved the scope is None and nothing here does anything.
"""

import re

from app.services import grounding, school_courses, tracks

PLACEMENT_LINE = school_courses.PLACEMENT_LINE
EXEMPT_AREAS = {"Math", "World language"}  # the sheet says these may vary for advanced students

_TRACK = r"(?:computer science(?: ?/ ?ai)?|cs ?/ ?ai|artificial intelligence|\bai\b|engineering|biomedical|biodesign|bio-?medical)"
_VERB = r"(?:switch|switching|change|changing|move|moving|transfer|transferring)"
SWITCH_TALK = [
    # Switching to a track by name ("switch to Engineering"), unless the word is about a degree, career or class.
    re.compile(r"\b" + _VERB + r"\s+(?:over\s+)?(?:to|into)\s+(?:the\s+)?" + _TRACK + r"(?:\s+(?:track|pathway))?\b(?!\s+(?:degree|major|career|field|program|classes|class|courses|course|school))", re.IGNORECASE),
    # Switching or leaving "your track" or "the pathway".
    re.compile(r"\b(?:" + _VERB + r"|leave|leaving|drop|dropping|quit|quitting)\s+(?:out of\s+)?(?:(?:your|the|this|a|another|different)\s+(?:\w+\s+){0,2})?(?:track|pathway)s?\b(?!\s+(?:courses?|classes|class))", re.IGNORECASE),
    re.compile(r"\bwrong (?:track|pathway)\b", re.IGNORECASE),
    re.compile(_TRACK + r"(?:\s+(?:track|pathway))?\s+(?:would|might|may|could|will)?\s*(?:suit|fit)s? you (?:better|best|more)\b", re.IGNORECASE),
    re.compile(_TRACK + r"(?:\s+(?:track|pathway))?\s+(?:would|might|may|could|will)\s+(?:suit|fit|be\s+(?:a\s+)?(?:better|best|stronger|easier))\b(?!\s+(?:degree|major|career))", re.IGNORECASE),
    re.compile(r"\b(?:better|best|stronger|easier)\s+(?:track|pathway)\b|\b(?:better|best)\s+(?:fit|choice|match)\b[^.?!]{0,30}\b(?:track|pathway)\b", re.IGNORECASE),
    re.compile(_TRACK + r"[^.?!]{0,40}\b(?:is|are)\s+(?:a\s+)?(?:better|worse)\b[^.?!]{0,30}\bthan\b[^.?!]{0,30}" + _TRACK, re.IGNORECASE),
]


def suggests_switching(sentence: str) -> bool:
    return any(pattern.search(sentence) for pattern in SWITCH_TALK)


def _names() -> tuple[re.Pattern | None, dict[str, str]]:
    """Every NeoCity class name (catalog, sheet wording, aliases) to its catalog id."""

    names: dict[str, str] = {course["name"].lower(): course["id"] for course in school_courses._data().get("courses") or []}
    data = tracks.section() or {}

    for alias, course_id in (data.get("course_aliases") or {}).items():
        names[alias.lower()] = course_id

    for track in tracks.items():
        for year in (track.get("years") or {}).values():
            for cell in year.values():
                if len(cell.get("course_ids") or []) == 1:
                    names.setdefault(cell["text"].lower(), cell["course_ids"][0])

    if not names:
        return None, {}

    pattern = re.compile(r"(?<![\w])(" + "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True)) + r")(?![\w])", re.IGNORECASE)

    return pattern, names


def _position(course_id: str) -> tuple[str, int] | None:
    """Where a class sits on a sheet (row, year), when it is on any."""

    for track in tracks.items():
        for item in tracks._classes_of(track, range(1, 5)):
            if item["id"] == course_id:
                return item["row"], item["year"]

    return None


def _sheet_class(track_id: str, row: str, year: int) -> str | None:
    track = tracks.get(track_id)
    found = [item for item in tracks._classes_of(track, range(year, year + 1)) if item["row"] == row] if track else []

    return found[0]["course"] if found else None


def names_in(text: str) -> list[str]:
    """Catalog ids of the NeoCity classes a text names."""

    pattern, names = _names()

    return list(dict.fromkeys(names[match.group(1).lower()] for match in pattern.finditer(text or ""))) if pattern else []


def names_sheet_class(text: str, found: dict | None) -> bool:
    """Whether a text names a class on the student's own sheet (so its source is cited)."""

    if not found or not found.get("track"):
        return False

    own = tracks.sheet_ids(found["track"])

    return any(course_id in own for course_id in names_in(text))


def check_text(text: str, found: dict | None, *, add_line: bool = True) -> str:
    """Whole sentences only. `found` is tracks.scope(profile); None leaves the text byte for byte."""

    if found is None or not text:
        return text

    pattern, names = _names()
    own = tracks.sheet_ids(found["track"]) if found["track"] else tracks.all_sheet_ids()
    courses = tracks._by_id()
    placement = []

    def edit(sentence: str) -> str | None:
        if suggests_switching(sentence):
            return None

        if not pattern:
            return sentence

        out = sentence

        for match in reversed(list(pattern.finditer(sentence))):
            course_id = names[match.group(1).lower()]

            if course_id in own:
                continue

            if (courses.get(course_id) or {}).get("area") in EXEMPT_AREAS:
                placement.append(course_id)
                continue

            where = _position(course_id) if found["track"] else None
            swap = _sheet_class(found["track"], *where) if where else None

            if not swap or swap.lower() in out.lower():
                return None

            out = out[: match.start()] + swap + out[match.end():]

        return out

    result = grounding.edit_sentences(text, edit)

    if placement and add_line and PLACEMENT_LINE not in result:
        result = (result.rstrip() + "\n\n" + PLACEMENT_LINE).strip()

    return result


# Plan fields that hold the model's or code's words (everything else is ids, names, links and data).
_SKIP = {"course", "name", "title_id", "slug", "id", "href", "url", "kind", "grade", "citation", "sheet_notes", "track", "track_year", "sheets", "resource", "career_slug", "description"}


def clean_plan(content: dict, found: dict | None) -> None:
    """Run the check over a plan's sentences; drop an item that is left empty, and a period left with no steps."""

    if found is None or not content:
        return

    def walk(node):
        if isinstance(node, dict):
            for key, value in list(node.items()):
                if key in _SKIP:
                    continue

                if isinstance(value, str):
                    node[key] = check_text(value, found, add_line=False)
                else:
                    walk(value)
        elif isinstance(node, list):
            for index, item in enumerate(node):
                if isinstance(item, str):
                    node[index] = check_text(item, found, add_line=False)
                else:
                    walk(item)

    walk(content)

    content["next_steps"] = [step for step in content.get("next_steps") or [] if not isinstance(step, dict) or (step.get("title") or "").strip()]

    for period in content.get("this_year") or []:
        period["steps"] = [step for step in period.get("steps") or [] if (step.get("text") if isinstance(step, dict) else step)]

    if "this_year" in content:
        content["this_year"] = [period for period in content["this_year"] if period.get("steps")]


def clean_step(step: dict, found: dict | None) -> dict | None:
    """A Home step with its words checked; None when its title is left empty."""

    if found is None:
        return step

    title = check_text(step.get("title", ""), found, add_line=False).strip()

    if not title:
        return None

    return {
        **step,
        "title": title,
        "why": check_text(step.get("why", ""), found, add_line=False),
        "how": [line for line in (check_text(item, found, add_line=False) for item in step.get("how") or []) if line.strip()],
    }

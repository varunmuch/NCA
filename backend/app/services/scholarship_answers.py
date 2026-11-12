"""
Scholarship and deadline answers that are direct and honest.

- Approved deadlines (deadlines.json entries with source, url, as_of) that fit the question and
  the student's grade go into the turn's context as sourced facts, dates written out in words so
  grounding can match what the reply says.
- A named award that is in neither the cache nor this turn's fetched pages is answered by code:
  "I don't have that one", and where to check. The name is never treated as real.
- The "I need your transcript" preamble is not put before an answer the cache, the pages or
  deadlines.json can give; it becomes one short optional line after it.

Nothing here reads or logs the student's name, ID, grades or message; the message is matched
locally and only the matching entries are returned.
"""

import re
from datetime import date

from app.services import info_needs, next_step_service, scholarship_lookup

DEADLINE_QUESTION = re.compile(
    r"\b(deadlines?|due|due date|fafsa|apply by|applications? (?:open|close)|register(?:ing)? for|sign up for|when (?:do|is|are|should|can))\b", re.IGNORECASE
)
KEYWORDS = {
    "fafsa": ("fafsa",),
    "bright futures": ("bright",),
    "sat": ("sat",),
    "act": ("act",),
    "psat": ("psat",),
    "ap": ("ap-", "ap "),
    "scholarship": ("scholarship", "bright", "fafsa"),
    "financial aid": ("fafsa", "aid"),
}
MAX_ENTRIES = 4
GENERIC = {
    "college", "university", "merit", "need", "based", "state", "federal", "florida", "athletic", "academic", "local", "private",
    "available", "good", "best", "more", "other", "any", "some", "which", "what", "my", "the", "a", "an", "for", "of", "and", "this",
    "that", "free", "full", "big", "great", "every", "all", "no", "your", "our", "their", "first", "new", "special",
}
GENERIC_NOUNS = r"(?:scholarship|grant|fellowship|award)s?"
NAMED = re.compile(rf"\b(?:[A-Z][\w'&.-]*\s+){{1,6}}{GENERIC_NOUNS}\b")
LOWER_NAMED = re.compile(rf"\b(?:the|about|called|named|for)\s+((?:[\w'&-]+\s+){{1,4}}{GENERIC_NOUNS})\b", re.IGNORECASE)
DONT_HAVE = "I don't have that one"


def is_deadline_question(text: str) -> bool:
    return bool(DEADLINE_QUESTION.search(text or ""))


def _words_date(value: str) -> str:
    """'2026-09-23' -> 'September 23, 2026 (2026-09-23)', so a reply's 'September 23' is grounded."""

    def convert(match: re.Match) -> str:
        try:
            day = date.fromisoformat(match.group())
        except ValueError:
            return match.group()

        return f"{day.strftime('%B')} {day.day}, {day.year} ({match.group()})"

    return re.sub(r"\d{4}-\d{2}-\d{2}", convert, value or "")


def relevant_deadlines(text: str, grade: int | None, today: date | None = None, entries: list[dict] | None = None) -> list[dict]:
    """Entries that match a word of the question, or fit the grade for a general deadline question. """

    today = today or date.today()
    lowered = (text or "").lower()
    pool = next_step_service.load_deadlines() if entries is None else entries
    wanted = [needles for word, needles in KEYWORDS.items() if re.search(rf"\b{re.escape(word)}\b", lowered)]
    chosen = []

    for entry in pool:
        if grade is not None and grade not in entry["grades"]:
            continue

        haystack = f"{entry['id']} {entry['title']}".lower()

        if any(needle in haystack for needles in wanted for needle in needles) or (not wanted and is_deadline_question(text)):
            chosen.append(entry)

    return chosen[:MAX_ENTRIES]


def deadlines_text(text: str, grade: int | None, today: date | None = None, entries: list[dict] | None = None) -> str:
    """Approved deadlines as sourced lines for the prompt and for grounding; empty when none fit."""

    lines = []

    for entry in relevant_deadlines(text, grade, today, entries):
        when = _words_date(entry["date"]) if entry.get("date") else ""
        rule = _words_date(entry.get("rule") or "")
        passed = " (this date has passed; say so)" if entry.get("date") and date.fromisoformat(entry["date"]) < (today or date.today()) else ""
        lines.append(
            f"- {entry['title']}: {when}{passed}{' - ' if when and rule else ''}{rule} "
            f"[source: {entry['source']}; {entry['url']}; as of {entry['as_of']}]"
        )

    return "\n".join(lines)


def answerable(text: str, deadline_text: str) -> bool:
    """The question can be answered from the cache, fetched pages or approved deadlines without the student's record."""

    return scholarship_lookup.is_scholarship_question(text) or bool(deadline_text)


def optional_line(request: dict) -> str:
    """One short line after the answer, in place of the up-front ask."""

    labels = [info_needs.ASKS[key]["label"] for key in request.get("keys", []) if key in info_needs.ASKS]

    if not labels:
        return ""

    joined = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]

    return f"If you want me to narrow this down, you can add {joined} below."


# ---- unknown named awards ----------------------------------------------------------------------

def named_awards(text: str) -> list[str]:
    """Award names the student typed (capitalized, or after 'the'/'about'), without generic phrases like 'college scholarships'."""

    found = [match.group().strip() for match in NAMED.finditer(text or "")]
    found += [match.group(1).strip() for match in LOWER_NAMED.finditer(text or "")]
    names = []

    for name in found:
        words = re.sub(r"^(?:the|a|an|about|called|named|for|my|any|this|that)\s+", "", name, flags=re.IGNORECASE).split()
        distinctive = [word for word in words[:-1] if word.lower().strip("'s") not in GENERIC]

        if distinctive and words:
            cleaned = " ".join(words)

            if cleaned.lower() not in (item.lower() for item in names):
                names.append(cleaned)

    return names


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def is_known(name: str, known_names: list[str], corpus: str) -> bool:
    """In the cache, or in this turn's fetched pages (a suffix like 'Pegasus Scholarship' counts for 'UCF Pegasus Scholarship')."""

    words = name.split()
    forms = {_squash(" ".join(words[start:])) for start in range(len(words) - 1)}
    forms |= {form[:-1] for form in forms if form.endswith("s")}
    haystack = [_squash(item) for item in known_names] + [_squash(corpus)]

    return any(form and any(form in item or (item and item in form and len(item) > 12) for item in haystack) for form in forms)


def known_names() -> list[str]:
    """Every award name the cache has, plus the state program's own name."""

    names = scholarship_lookup.cached_names()
    state = (scholarship_lookup._data().get("state") or {}).get("bright_futures") or {}

    return names + ([state["name"]] if state.get("name") else [])


def unknown_awards(text: str, known_names: list[str], corpus: str = "") -> list[str]:
    return [name for name in named_awards(text) if not is_known(name, known_names, corpus)]


def where_to_check(college_ids: list[str] | None = None) -> str:
    pages = []
    data = scholarship_lookup._data()

    for college_id in college_ids or []:
        page = (data["colleges"].get(college_id) or {}).get("page")

        if page and scholarship_lookup.allowed(page):
            pages.append(page)

    state = next((page for page in scholarship_lookup.STATE_AID_PAGES if scholarship_lookup.allowed(page)), "")
    college = f" the college's financial aid page ({pages[0]})" if pages else " the college's own financial aid page"

    return f"Check{college}" + (f" or {state}" if state else "") + ", or ask your school counselor."


def unknown_award_sentence(name: str, college_ids: list[str] | None = None) -> str:
    return f"{DONT_HAVE}: I can't find \"{name}\" in the scholarship information I use, so I can't say what it offers or whether it is real. {where_to_check(college_ids)}"


def apply_unknown_awards(reply: str, student_text: str, unknown: list[str], college_ids: list[str] | None = None) -> str:
    """
    Code-built answer for awards that aren't known: the model's sentences that name one are
    removed, and when the student asked only about unknown awards the reply is just the code
    sentence(s). The name appears only inside the "I don't have that one" sentence.
    """

    if not unknown:
        return reply

    from app.services import grounding

    code = "\n\n".join(unknown_award_sentence(name, college_ids) for name in unknown)
    only_unknown = not (
        scholarship_lookup.is_scholarship_question(re.sub("|".join(re.escape(name) for name in unknown), " ", student_text, flags=re.IGNORECASE))
        or re.search(r"\bfafsa\b", student_text, re.IGNORECASE)
    )

    if only_unknown:
        return code

    def edit(sentence: str) -> str | None:
        return None if any(name.lower() in sentence.lower() for name in unknown) else sentence

    return (code + "\n\n" + grounding.edit_sentences(reply, edit)).strip()

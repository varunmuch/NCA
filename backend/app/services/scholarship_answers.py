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


def grounding_months() -> str:
    from app.services import grounding

    return grounding.MONTHS


def deadline_line(entry: dict, today: date | None = None) -> str:
    """One sourced line. A date on an entry that says it is open now is labeled as when it opened, never as a deadline."""

    when = _words_date(entry["date"]) if entry.get("date") else ""
    rule = _words_date(entry.get("rule") or "")
    is_open = bool(when) and bool(re.search(r"\bopen(?:s|ed)?\b", f"{entry['id']} {rule}", re.IGNORECASE))
    label = "opened on " if is_open else ("due " if when else "")
    passed = " (this date has passed; say so)" if entry.get("date") and not is_open and date.fromisoformat(entry["date"]) < (today or date.today()) else ""
    note = " (this is when it opened, not a due date; no due date is listed here, so say you don't have one)" if is_open else ""

    return (
        f"- {entry['title']}: {label}{when}{passed}{note}{' - ' if when and rule else ''}{rule} "
        f"[source: {entry['source']}; {entry['url']}; as of {entry['as_of']}]"
    )


def deadlines_text(text: str, grade: int | None, today: date | None = None, entries: list[dict] | None = None) -> str:
    """Approved deadlines as sourced lines for the prompt and for grounding; empty when none fit."""

    return "\n".join(deadline_line(entry, today) for entry in relevant_deadlines(text, grade, today, entries))


def bright_futures_text() -> str:
    """The state program's sourced levels and rules as lines for the prompt and for grounding; empty when the data lacks them."""

    data = scholarship_lookup._data()
    rules = (data.get("state") or {}).get("bright_futures") or {}
    levels = rules.get("levels") or []

    if not levels:
        return ""

    lines = [f"- {rules.get('name', 'Florida Bright Futures Scholarship')}: " + " ".join(rules.get("common") or [])]

    for level in levels:
        lines.append(
            f"- {level['name']}: {level['weighted_gpa']:.2f} weighted GPA, SAT {level['sat']} or ACT {level['act']} or CLT {level['clt']}, "
            f"{level['volunteer_hours']} volunteer hours or {level['paid_hours']} paid hours."
        )

    lines.append(f"- {rules.get('hours_rule', '')} {rules.get('changes', '')}".rstrip())
    lines.append(f"[source: {rules.get('source', '')}; {rules.get('source_url', '')}; as of {data.get('retrieved', '')}]")

    return "\n".join(lines)


def hours_range() -> str:
    """'75 to 100' from the Bright Futures data, or '' when it isn't there."""

    levels = ((scholarship_lookup._data().get("state") or {}).get("bright_futures") or {}).get("levels") or []
    hours = [level["volunteer_hours"] for level in levels if level.get("volunteer_hours")]

    return f"{min(hours)} to {max(hours)}" if hours else ""


def cited_facts(reply: str, deadline_entries: list[dict], with_bright_futures: bool) -> list[dict]:
    """Sources entries (with their text) for the sourced deadline and Bright Futures facts the reply uses."""

    cited = []
    lowered = reply.lower()

    for entry in deadline_entries:
        day = _words_date(entry["date"]).split(" (")[0] if entry.get("date") else ""
        day_short = day.rsplit(",", 1)[0].lower() if day else ""

        entry_dates = re.findall(rf"\b(?:{grounding_months()})\.?\s+\d{{1,2}}", deadline_line(entry), re.IGNORECASE)

        # Cited only when the reply uses this entry's date or its full title, never a shared word like "Florida".
        if (entry["title"] and entry["title"].lower() in lowered) or (day_short and day_short in lowered) or any(d.lower() in lowered for d in entry_dates):
            cited.append({"id": f"DL{len(cited) + 1}", "title": entry["title"], "url": entry["url"], "as_of": entry["as_of"], "text": deadline_line(entry)})

    # Cached award names are cited by scholarship_lookup.cited_sources, not twice here.

    text = bright_futures_text() if with_bright_futures else ""

    if text and re.search(r"bright futures|academic scholars|medallion", lowered):
        rules = scholarship_lookup._data()["state"]["bright_futures"]
        cited.append({"id": f"BF{len(cited) + 1}", "title": rules.get("name", "Bright Futures"), "url": rules.get("source_url", ""), "as_of": scholarship_lookup._data().get("retrieved", ""), "text": text})

    return cited


def answerable(text: str, deadline_text: str) -> bool:
    """The question can be answered from the cache, fetched pages or approved deadlines without the student's record."""

    return scholarship_lookup.is_scholarship_question(text) or bool(deadline_text)


def optional_line(request: dict) -> str:
    """One short line after the answer, in place of the up-front ask."""

    labels = [info_needs.ASKS[key]["label"] for key in request.get("keys", []) if key in info_needs.ASKS]

    if not labels:
        return ""

    # One item only, to keep the answer short; the label's own "so I can see..." tail is dropped.
    first = labels[0].split(", so ")[0]

    return f"If you want me to narrow this down, you can add {first} below."


CONFIRM_WORDS = re.compile(r"official|check (?:with|out)|school counselor|don['\u2019]t have", re.IGNORECASE)


def confirm_line(reply: str) -> str:
    """A scholarship answer always says where amounts and deadlines are confirmed; empty when the reply already does."""

    if CONFIRM_WORDS.search(reply or ""):
        return ""

    return "Amounts and deadlines can change, so confirm them on the official page or with your school counselor."


def no_detail_sentence(college_ids: list[str] | None = None) -> str:
    """Plain decline plus where to check, for a figure or requirement the data does not hold."""

    return "I don't have that exact detail in my data. " + where_to_check(college_ids)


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


# ---- every award named is sourced ---------------------------------------------------------------

def state_names() -> list[str]:
    """The Bright Futures program and level names (sourced by the state block, not by a college page)."""

    state = (scholarship_lookup._data().get("state") or {}).get("bright_futures") or {}

    return [name for name in [state.get("name", ""), "Bright Futures", *(level["name"] for level in state.get("levels") or [])] if name]


def remove_unsourced_awards(reply: str, awards: list[dict], corpus: str = "") -> tuple[str, list[str]]:
    """
    Drop each sentence that names an award with no dated, allow-listed source this turn.
    The model may name any award in the whole cache (it is in grounding's reach) or invent one;
    only awards in `awards` with a source URL and a fetch or retrieved date, plus the state
    program, may stay. Returns (reply, names removed).
    """

    from app.services import grounding

    backed = [award["name"] for award in awards if scholarship_lookup.is_sourced(award)]
    backed_all = backed + state_names()
    unbacked = [name for name in [*scholarship_lookup.cached_names(), *(award["name"] for award in awards)] if name not in backed_all]
    backed_corpus = "\n".join(f"{award['name']} {award['for']} {award['source_url']}" for award in awards if scholarship_lookup.is_sourced(award))
    page_text = corpus if any(award.get("origin") == "live" and scholarship_lookup.is_sourced(award) for award in awards) else ""
    removed: list[str] = []

    def edit(sentence: str) -> str | None:
        bad = [name for name in unbacked if scholarship_lookup.mentions_award(sentence, name) and not any(scholarship_lookup.mentions_award(sentence, ok) for ok in backed_all if ok != name)]
        bad += unknown_awards(sentence, backed_all, backed_corpus + "\n" + page_text)

        if not bad:
            return sentence

        removed.extend(bad)

        return None

    out = grounding.edit_sentences(reply, edit)

    return (out if out.strip() else FALLBACK_NO_AWARD), list(dict.fromkeys(removed))


FALLBACK_NO_AWARD = "I don't have a sourced scholarship to name for that. Check each college's official scholarship page, or ask your school counselor."


def ensure_may_qualify(reply: str, awards: list[dict]) -> str:
    """A reply that names an award says the student may qualify, in code, never leaving it to the model."""

    names = [award["name"] for award in awards if scholarship_lookup.is_sourced(award)] + state_names()

    if not any(scholarship_lookup.mentions_award(reply, name) for name in names) or scholarship_lookup.MAY_QUALIFY.search(reply):
        return reply

    return reply.rstrip() + " You may qualify for some of these; check each official page."


def ensure_where_to_check(reply: str, awards: list[dict], college_ids: list[str] | None = None) -> str:
    """When no sourced award is named, say so plainly and where to check, in code; never a model-made "which page" question."""

    names = [award["name"] for award in awards if scholarship_lookup.is_sourced(award)] + state_names()

    if any(scholarship_lookup.mentions_award(reply, name) for name in names):
        return reply

    return (reply.rstrip() + "\n\nI don't have a sourced scholarship to name for that. " + where_to_check(college_ids)).strip()

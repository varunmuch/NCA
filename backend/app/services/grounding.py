"""
Find factual claims in a counselor reply that no provided source supports.

Checked claim kinds, each a specific figure or name a student could act on:
  money (salaries, wages, costs), percent (growth, pass rates), date
  (deadlines), year, gpa, url, award (named scholarships and grants)

A claim is grounded when the same value of the same kind appears in the
source text the reply was written from (catalog data, the student's own
words, later search results): "100%" needs a percentage of 100, not the
number 100 somewhere. The few official sites the counselor may point
students to (REFERRAL_DOMAINS) are always allowed as links.

Pay and percentages are also checked against the career they describe.
With per-career sources (scopes), a figure in a sentence that names a
career, or follows one, must come from that career's own source, so the
median of one job can't be passed off as another's.

ground_reply() removes the sentences that carry ungrounded claims and adds
one plain note saying where to check instead. It never adds a fact.
"""

import re


REFERRAL_DOMAINS = (
    "bls.gov",
    "onetonline.org",
    "mynextmove.org",
    "careeronestop.org",
    "studentaid.gov",
    "collegeboard.org",
    "bigfuture.collegeboard.org",
)

MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December|"
    "Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
)

PATTERNS = {
    "money": re.compile(
        r"\$\s?\d+(?:,\d{3})*(?:\.\d+)?(?:\s?(?:k|K|thousand|million|billion)\b)?"
        r"|\b\d+(?:,\d{3})*(?:\.\d+)?\s?(?:dollars|USD)\b"
    ),
    "percent": re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|percent\b)"),
    "date": re.compile(
        rf"\b(?:{MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?:,?\s+\d{{4}})?"
        # A real month and day, so "24/7" isn't read as a date.
        r"|\b(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?:/\d{2,4})?\b"
    ),
    "year": re.compile(r"\b(?:19|20)\d{2}\b"),
    "gpa": re.compile(
        r"\b[0-4]\.\d{1,2}\b(?=[^.\n]{0,15}\bGPA\b)|\bGPA\b[^.\n]{0,20}?\b[0-4]\.\d{1,2}\b"
    ),
    "url": re.compile(
        # Trailing punctuation belongs to the sentence, not the link.
        r"https?://[^\s)>\]]*[^\s)>\].,;:!?]|\bwww\.[^\s)>\]]*[^\s)>\].,;:!?]"
        r"|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:gov|edu|org|com)\b(?:/[^\s)>\]]*[^\s)>\].,;:!?])?",
        re.IGNORECASE,
    ),
    "award": re.compile(
        r"\b(?:[A-Z][\w'&.-]*\s+){1,6}(?:Scholarship|Scholars|Grant|Fellowship|Award)s?\b"
    ),
}

# Crisis help is never removed, whatever else its sentence contains.
SAFETY = re.compile(r"\b(?:988|911|741741)\b|crisis|lifeline|hotline|emergency", re.IGNORECASE)

# Figures that belong to one career and are checked against its source.
SCOPED_KINDS = ("money", "percent")

# What recalled past-chat words (the student's own, from earlier conversations)
# may ground: numbers about the student themselves. Never a deadline, an award
# name or a link, which must come from sourced data or this conversation.
RECALLED_KINDS = ("money", "percent", "gpa")

NOTE = (
    "I left out a number or name I couldn't verify. For current figures, "
    "your school counselor or an official site like bls.gov or studentaid.gov can help."
)


def _squash(text: str) -> str:
    return re.sub(r"[\s,]+", "", text.lower())


def find_claims(text: str) -> list[dict]:
    """Every checkable claim in text, as {kind, text, start, end}."""

    claims = []
    taken: list[tuple[int, int]] = []

    # Specific kinds first, so "$1,200" isn't also read as a year.
    for kind in ("url", "money", "percent", "date", "gpa", "award", "year"):
        for match in PATTERNS[kind].finditer(text):
            start, end = match.span()

            if any(start < other_end and end > other_start for other_start, other_end in taken):
                continue

            taken.append((start, end))
            claims.append({"kind": kind, "text": match.group().strip(), "start": start, "end": end})

    return sorted(claims, key=lambda claim: claim["start"])


def value_of(claim: dict) -> str:
    """A comparable value: '$97,550' and '97,550 dollars' both -> '97550'."""

    kind, text = claim["kind"], claim["text"]

    if kind in ("money", "percent", "gpa"):
        number = re.search(r"\d+(?:,\d{3})*(?:\.\d+)?", text)
        value = float(number.group().replace(",", "")) if number else 0.0
        scale = re.search(r"\b(k|K|thousand|million|billion)\b", text)

        if kind == "money" and scale:
            value *= {"k": 1e3, "K": 1e3, "thousand": 1e3, "million": 1e6, "billion": 1e9}[scale.group(1)]

        return f"{value:.2f}"

    if kind == "year":
        return text

    return _squash(text)


def index_claims(text: str) -> set[tuple[str, str]]:
    return {(claim["kind"], value_of(claim)) for claim in find_claims(text)}


def career_pattern(title: str) -> re.Pattern:
    # "Graphic Designers" also matches "graphic designer".
    lowered = title.lower()
    return re.compile(rf"\b{re.escape(lowered[:-1] if lowered.endswith('s') else lowered)}")


def _is_grounded(
    claim: dict,
    corpus: str,
    corpus_index: set,
    scoped_index: set | None,
    recalled_index: set | None = None,
) -> bool:
    kind = claim["kind"]

    if kind == "url":
        value = claim["text"]
        host = re.sub(r"^https?://|^www\.", "", value.lower()).split("/")[0].rstrip(".")

        if any(host == domain or host.endswith("." + domain) for domain in REFERRAL_DOMAINS):
            return True

        return value.lower().rstrip("/.") in corpus.lower()

    if kind == "award":
        # "The Bright Futures Scholarship" at the start of a sentence is the cached award, not a new name.
        squashed = _squash(corpus)
        name = re.sub(r"^(?:the|a|an|this|that|these|those|your|my|our|its)\s+", "", claim["text"].strip(), flags=re.IGNORECASE)
        forms = {_squash(claim["text"]), _squash(name)}
        forms |= {form[:-1] for form in forms if form.endswith("s")}

        return any(form in squashed for form in forms if form)

    if kind == "date":
        # Names and dates may appear in the student's own lowercase words.
        return _squash(claim["text"]) in _squash(corpus)

    if scoped_index is not None and kind in SCOPED_KINDS:
        return (kind, value_of(claim)) in scoped_index

    if (kind, value_of(claim)) in corpus_index:
        return True

    return bool(recalled_index) and kind in RECALLED_KINDS and (kind, value_of(claim)) in recalled_index


def ungrounded_claims(
    text: str,
    corpus: str,
    scopes: list[tuple[str, str]] | None = None,
    recalled: str = "",
) -> list[dict]:
    """
    Claims in text that the corpus doesn't support. scopes = [(career
    title, that career's source text)]: pay and percentages near a career's
    name must match that career's source. recalled = the student's words from
    earlier chats: consulted only for RECALLED_KINDS, and never for a figure
    that is checked against a career's source.
    """

    corpus_index = index_claims(corpus)
    recalled_index = index_claims(recalled) if recalled else None
    patterns = [(career_pattern(title), index_claims(source)) for title, source in scopes or []]
    lowered = text.lower()
    unsupported = []

    # The careers each position is about: named there, or most recently named.
    mentions = sorted(
        (match.start(), index)
        for index, (pattern, _) in enumerate(patterns)
        for match in pattern.finditer(lowered)
    )

    # Sentence edges: end punctuation followed by space, or a line break.
    # (A plain "." would split "$46.90".)
    edges = [0, *(match.end() for match in re.finditer(r"[.!?](?=\s)|\n", text)), len(text)]

    for claim in find_claims(text):
        scoped_index = None

        if mentions:
            # Careers named in the same sentence, else the last one named before.
            sentence_start = max(edge for edge in edges if edge <= claim["start"])
            sentence_end = min(edge for edge in edges if edge >= claim["end"])
            here = {index for position, index in mentions if sentence_start <= position < sentence_end}
            before = [index for position, index in mentions if position < claim["start"]]
            about = here or ({before[-1]} if before else set())

            if about:
                scoped_index = set().union(*(patterns[index][1] for index in about))

        if not _is_grounded(claim, corpus, corpus_index, scoped_index, recalled_index):
            unsupported.append(claim)

    return unsupported


# A full stop after "U.S." or "e.g." does not end a sentence: cutting there left fragments like "and $132,110 in Florida."
_ABBREV = r"(?:(?<=\bU\.S\.)|(?<=\bU\.S\.A\.)|(?<=\be\.g\.)|(?<=\bi\.e\.)|(?<=\bPh\.D\.)|(?<=\bDr\.)|(?<=\bSt\.))"
# Split at every sentence end, except an abbreviation followed by a lowercase word (the same sentence going on).
# Only lowercase: a capital, digit or "$" after "U.S." starts a new sentence, so a crisis line never shields the next claim.
SENTENCE_END = re.compile(r"(?<=[.!?])(?:(?<!\bU\.S\.)(?<!\bU\.S\.A\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bPh\.D\.)(?<!\bDr\.)(?<!\bSt\.)\s+|" + _ABBREV + r"\s+(?![a-z]))")


def ground_reply(
    reply: str,
    corpus: str,
    scopes: list[tuple[str, str]] | None = None,
    *,
    note: bool = True,
    recalled: str = "",
) -> tuple[str, list[dict]]:
    """
    The reply without sentences that carry ungrounded claims, plus the
    claims removed. Unchanged when every claim is supported.
    """

    removed = ungrounded_claims(reply, corpus, scopes, recalled)

    if not removed:
        return reply, []

    bad = [(claim["start"], claim["end"]) for claim in removed]
    kept_lines = []
    offset = 0

    for line in reply.split("\n"):
        bullet = re.match(r"^(\s*(?:[-*•]|\d{1,2}[.)])\s+)", line)
        prefix = bullet.group(1) if bullet else ""
        kept = []
        cursor = offset + len(prefix)

        for sentence in SENTENCE_END.split(line[len(prefix):]):
            start = reply.find(sentence, cursor) if sentence else cursor
            end = start + len(sentence)
            cursor = end

            if SAFETY.search(sentence) or not any(start <= claim_start < end for claim_start, _ in bad):
                kept.append(sentence)

        sentences = [item for item in SENTENCE_END.split(line[len(prefix):])]

        if kept == sentences:
            kept_lines.append(line)
        elif any(item.strip() for item in kept):
            kept_lines.append(prefix + " ".join(kept))
        else:
            # A line whose every sentence was removed is dropped (tidy_markup then checks the heading above it).
            kept_lines.append(REMOVED)

        offset += len(line) + 1

    text = tidy_markup(re.sub(r"\n{3,}", "\n\n", "\n".join(kept_lines)).strip())

    if text == reply.strip():
        # Every flagged claim sat in a safety sentence that had to stay.
        return reply, []

    if note:
        text = (text + "\n\n" + NOTE).strip() if text else NOTE

    return text, removed


# ---- links ----------------------------------------------------------------------------------------

# One line only (never runs across a newline), one level of nested parentheses in the target.
MD_LINK = re.compile(r"!?\[([^\]\n]{0,200})\]\([ \t]*((?:[^()\s]|\([^()\s]*\))*)[^)\n]*\)")


def neutralize_links(reply: str) -> str:
    """
    Markdown links become plain text before grounding: chat shows text, not markdown, and a path
    the model made up ("/career/x") is not an app route. A link to a web address keeps the
    address after its label, where the url check can ground it or remove the sentence. A relative
    path keeps only the label.
    """

    def swap(match: re.Match) -> str:
        label, target = match.group(1).strip(), match.group(2)

        if re.match(r"(?:https?://|www\.)", target, re.IGNORECASE):
            return f"{label} ({target})" if label and label != target else target

        return label

    # A line with crisis or safety help is never touched, so a broken link can't swallow it.
    return "\n".join(line if SAFETY.search(line) else MD_LINK.sub(swap, line) for line in (reply or "").split("\n"))


# ---- whole-sentence edits and clean-up ------------------------------------------------------------

REMOVED = "\x00"  # stands for a line whose every sentence was removed, until tidy_markup has run
EMPTY_ITEM = re.compile(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])[\s*_:]*$")
HEADING = re.compile(r"^\s*(?:#{1,6}\s+\S.*|\*\*[^*\n]{1,60}:\*\*|\*\*[^*\n]{1,60}\*\*:|[^\n]{1,60}:)\s*$")
NUMBERED = re.compile(r"^(\s*)(\d{1,2})([.)])(\s+.*)$")


def tidy_markup(text: str) -> str:
    """
    After sentences were removed: drop list items with no text, headings with nothing under
    them, and renumber the numbered items that remain. Never adds words.
    """

    lines = [line for line in text.split("\n") if not EMPTY_ITEM.match(line)]

    changed = True

    while changed:
        changed = False

        for index, line in enumerate(lines):
            if not HEADING.match(line) or line == REMOVED or SAFETY.search(line):
                continue

            after = next((item for item in lines[index + 1:] if item.strip()), None)

            if after == REMOVED:
                # What stood under this heading was removed: keep it only if list items still follow.
                after = next((item for item in lines[index + 1:] if item.strip() and item != REMOVED), None)

                if after is None or not re.match(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])\s+\S", after):
                    del lines[index]
                    changed = True
                    break

                continue

            if after is None or (HEADING.match(after) and not NUMBERED.match(after) and not after.lstrip().startswith(("-", "*", "\u2022"))):
                del lines[index]
                changed = True
                break

    out = []
    expected = 0

    for line in lines:
        match = NUMBERED.match(line)

        if line == REMOVED:
            continue

        if not match:
            if line.strip():
                expected = 0

            out.append(line)
            continue

        # A run that starts at 1 is numbered again from 1 after items were dropped.
        if expected == 0:
            expected = 1 if match.group(2) == "1" else -1

        if expected > 0:
            out.append(f"{match.group(1)}{expected}{match.group(3)}{match.group(4)}")
            expected += 1
        else:
            out.append(line)

    return re.sub(r"\n{3,}", "\n\n", "\n".join(line for line in out if line != REMOVED)).strip()


def _protected(line: str) -> bool:
    """Crisis help, a trusted-adult line or the check-in sentence is never dropped with a removed item."""

    from app.services import safety

    return bool(SAFETY.search(line) or safety.TRUSTED_ADULT.search(line) or "check in with you" in line.lower())


AWARD_WORDS = re.compile(r"\b(?:scholarship|scholars|award|grant|fellowship|merit|program)\b", re.IGNORECASE)


def _own_item(line: str) -> bool:
    """A sub-bullet, or a line that names an award, is its own item: it goes only by its own sentences, never with its parent."""

    return bool(re.match(r"^\s*(?:[-*\u2022]|\d{1,2}[.)])\s+\S", line) or AWARD_WORDS.search(line))


def edit_sentences(reply: str, edit) -> str:
    """
    Apply edit(sentence) -> str | None to every sentence, line by line (None removes it; a crisis
    sentence is never touched). The reply comes back byte for byte when nothing changed.
    """

    out_lines = []
    changed = False
    orphan_indent = -1  # indent of a list item that was removed; its indented detail lines go with it

    for line in reply.split("\n"):
        indent = len(line) - len(line.lstrip())

        if orphan_indent >= 0 and line.strip() and indent > orphan_indent and not _protected(line) and not _own_item(line):
            out_lines.append(REMOVED)
            changed = True
            continue

        if not (orphan_indent >= 0 and line.strip() and indent > orphan_indent):
            orphan_indent = -1

        bullet = re.match(r"^(\s*(?:[-*\u2022]|\d{1,2}[.)])\s+)", line)
        prefix = bullet.group(1) if bullet else ""
        sentences = SENTENCE_END.split(line[len(prefix):])
        kept = []

        for sentence in sentences:
            new = sentence if not sentence.strip() or SAFETY.search(sentence) else edit(sentence)

            if new != sentence:
                changed = True

            if new is not None and new.strip():
                kept.append(new)

        if kept == sentences:
            out_lines.append(line)
        elif kept:
            out_lines.append(prefix + " ".join(kept))
        elif not sentences or not any(item.strip() for item in sentences):
            out_lines.append(line)
        else:
            out_lines.append(REMOVED)

            if bullet:
                orphan_indent = indent

    return tidy_markup("\n".join(out_lines)) if changed else reply


# ---- condition 1: career facts match the catalog data of the turn ----------------------------------

GROWTH_UP = re.compile(r"\b(?:growing|grows?|booming|in[- ]demand|high demand|strong demand|expanding|thriving|rising)\b", re.IGNORECASE)
GROWTH_DOWN = re.compile(r"\b(?:shrinking|shrinks?|declining|declines?|dwindling|fewer jobs)\b", re.IGNORECASE)
NEGATED = re.compile(r"\b(?:not|isn't|aren't|no|never|n't|isn\u2019t|aren\u2019t)\b", re.IGNORECASE)
PAY_WORDS = re.compile(r"\b(?:earn\w*|salar(?:y|ies)|pay|paid|make[s]?|median|wages?|income|per year|a year|annual\w*|an hour|per hour|hourly)\b", re.IGNORECASE)
COST_WORDS = re.compile(r"\b(?:tuition|scholarship\w*|cost\w*|loans?|afford\w*|debt|fees?|grant\w*)\b", re.IGNORECASE)
LEVELS = (
    ("doctor", re.compile(r"\b(?:doctoral|doctorate|ph\.?d|professional degree)\b", re.IGNORECASE)),
    ("master", re.compile(r"\bmaster'?s?\b|\bmaster\u2019s\b", re.IGNORECASE)),
    ("bachelor", re.compile(r"\bbachelor'?s?\b|\bbachelor\u2019s\b|\bfour-year degree\b", re.IGNORECASE)),
    ("associate", re.compile(r"\bassociate'?s?\b|\bassociate\u2019s\b|\btwo-year degree\b", re.IGNORECASE)),
    ("high school", re.compile(r"\bhigh school diploma\b|\bGED\b", re.IGNORECASE)),
    ("certificate", re.compile(r"\bcertificates?\b|\bcertification\b", re.IGNORECASE)),
)


def career_name_pattern(title: str, extra: list[str] | None = None) -> re.Pattern:
    """'Graphic Designers' also matches 'graphic designer' and 'graphic design'."""

    names = []

    for name in [title, *(extra or [])]:
        lowered = name.lower().strip()
        lowered = lowered[:-1] if lowered.endswith("s") else lowered
        lowered = lowered[:-2] if lowered.endswith("er") and len(lowered) > 6 else lowered
        names.append(re.escape(lowered))

    return re.compile(r"\b(?:" + "|".join(names) + ")")


def _pay_values(fact: dict) -> list[float]:
    values = [fact.get(key) for key in ("median_us", "median_fl", "p10_us", "p90_us", "p10_fl", "p90_fl", "hourly_us", "hourly_fl")]

    return [float(value) for value in values if value]


def _near(value: float, known: list[float]) -> bool:
    return any(abs(value - item) <= max(0.5, item * 0.005) for item in known)


def check_career_facts(reply: str, facts: dict[str, dict]) -> str:
    """
    A sentence that names a career in `facts` (or follows one) and states growth, pay or
    education must agree with that career's data: a growth word with the wrong sign is replaced
    by a sentence built from the data and its source (a second one for the same career is
    removed), a pay figure the data doesn't show or an education level it doesn't list is
    removed. Careers without data are never touched. Whole sentences only.
    """

    if not facts or not reply:
        return reply

    patterns = [(key, career_name_pattern(fact["title"], fact.get("names"))) for key, fact in facts.items() if fact.get("title")]
    focus: list[str] = []
    corrected: set[str] = set()

    def edit(sentence: str) -> str | None:
        named = [key for key, pattern in patterns if pattern.search(sentence.lower())]

        if named:
            focus[:] = named

        about = named or (focus[:1] if len(patterns) >= 1 and focus else [])

        if not about or sentence.rstrip().endswith("?"):
            return sentence

        data = [facts[key] for key in about]

        # Growth: the sign of the data decides.
        growth = [fact["growth_percent"] for fact in data if fact.get("growth_percent") is not None]

        if len(about) == 1 and growth:
            wrong = (GROWTH_UP.search(sentence) and growth[0] < 0 and not NEGATED.search(sentence)) or (
                GROWTH_DOWN.search(sentence) and growth[0] > 0 and not NEGATED.search(sentence)
            )

            if wrong:
                key = about[0]

                if key in corrected:
                    return None

                corrected.add(key)
                fact = facts[key]
                period = f", {fact['period']}" if fact.get("period") else ""
                where = f" ({fact['outlook_source']})" if fact.get("outlook_source") else ""

                return f"{fact['title']} jobs are projected to change by {growth[0]}%{period}{where}."

        # Pay: a figure for this career must be one of its published numbers.
        if PAY_WORDS.search(sentence) and not COST_WORDS.search(sentence):
            known = [value for fact in data for value in _pay_values(fact)]

            if known:
                for claim in find_claims(sentence):
                    if claim["kind"] == "money" and not _near(float(value_of(claim)), known):
                        return None

        # Education: a level named for this career must be in its education data.
        allowed = " ".join(fact.get("education", "") for fact in data)

        if any(fact.get("education") for fact in data):
            for stem, pattern in LEVELS:
                if pattern.search(sentence) and not pattern.search(allowed) and not (stem in allowed.lower()):
                    return None

        return sentence

    return edit_sentences(reply, edit)


# ---- condition 2: no claimed action without a result ------------------------------------------------

_AUX = r"(?:I|let me|I(?:'|\u2019)ll|I will|I(?:'|\u2019)ve|I have|I(?:'|\u2019)m|I am)"
_ADV = r"(?:(?:just|also|already|now|gone ahead and|went ahead and|quickly)\s+)?"
ACTION_CLAIMS = {
    "open": re.compile(rf"\b{_AUX}\s+{_ADV}(?:open(?:ed|ing)?|pull(?:ed|ing)? up|navigat\w+|tak(?:e|ing) you|took you|brought you|bring(?:ing)? you)\b", re.IGNORECASE),
    "write": re.compile(
        rf"\b{_AUX}\s+{_ADV}(?:add(?:ed|ing)?|sav(?:e|ed|ing)|creat(?:e|ed|ing)|mark(?:ed|ing)?|log(?:ged|ging)?|updat(?:e|ed|ing)|"
        r"set(?:ting)?|chang(?:e|ed|ing)|remov(?:e|ed|ing)|delet(?:e|ed|ing)|schedul(?:e|ed|ing)|bookmark(?:ed|ing)?|book(?:ed|ing)?|"
        r"complet(?:e|ed|ing)|check(?:ed|ing) off|submit(?:ted|ting)?|sent|send(?:ing)?)\b",
        re.IGNORECASE,
    ),
}
OPEN_KINDS = {"open_page", "refresh", "refresh_majors", "show_colleges"}
WRITE_KINDS = {
    "add_step", "save_career", "set_goal", "complete_step", "remove_step", "unsave_career", "update_profile",
    "change_minor", "log_service_hours", "set_target_college", "update_plan", "record_update", "refresh", "refresh_majors",
}


def check_action_claims(reply: str, actions: list[dict]) -> str:
    """
    A sentence in which the counselor says it did or will do something in the app ("I'll open",
    "I saved", "I added") stays only when an action result of this turn backs that kind of action
    (open_page or a navigate/href result for opening; a save/add/update result for the rest).
    Otherwise the whole sentence is removed. Questions are never claims.
    """

    results = [item for item in actions or [] if item.get("kind") != "ask"]
    backed = {
        "open": any(item.get("navigate") or item.get("kind") in OPEN_KINDS for item in results),
        "write": any(item.get("kind") in WRITE_KINDS for item in results),
    }

    def edit(sentence: str) -> str | None:
        if sentence.rstrip().endswith("?"):
            return sentence

        for kind, pattern in ACTION_CLAIMS.items():
            if pattern.search(sentence) and not backed[kind]:
                return None

        return sentence

    return edit_sentences(reply, edit)

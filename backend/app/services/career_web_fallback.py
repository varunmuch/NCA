"""
A page for a career that has no official occupation (CLAUDE.md rule 11 (c)).

Why: a student may name a real job that O*NET does not list ("drone cinematographer"). Official
sources always come first (career_expansion.ensure_career). Only when it answers "not an official
job title" does this module search allow-listed sites, draft a page from what they say, show it
right away labeled "From web sources, not yet checked", and queue it for staff review. A draft
never joins the official catalog until staff approve it (see apply_review).

Rules kept here:
- The search request holds only the cleaned career phrase plus fixed words. No student name, id,
  grades or message text ever reaches this module: it takes the phrase and a care flag, nothing else.
- Result URLs and every fetch go through scholarship_lookup.allowed (https, port 443, domain list,
  at most 3 redirects, streaming size cap). Off-list results are dropped before any fetch.
- Page text is parsed locally, filtered, and every fact is copied word for word from one cited page
  (validate_draft). A fact without a citation, or whose words are not on its page, is dropped, so no
  pay, growth or education number appears unless it is on the cited page. No model writes the draft.
- Drafts live in their own file, outside career_catalog, so quiz, Picked for you and rankings never
  see them. Logs hold host names and counts only: never a phrase, a query or page text.
"""

import asyncio
import json
import logging
import os
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from app.services import career_catalog, career_expansion, safety, scholarship_lookup as sl, update_queue

logger = logging.getLogger("cie.web_fallback")
# httpx logs every request URL at INFO; the search URL holds the career phrase, so keep it out of logs.
logging.getLogger("httpx").setLevel(logging.WARNING)

DRAFTS_PATH = career_catalog.ADDED_PATH.parent / "draft_careers.json"
DATA_FILE = "draft_careers"  # data_file name on the queued proposal

LABEL = "From web sources, not yet checked"
NOTE = "A school counselor hasn't checked this page yet. Use the links to see where each fact came from."
MISSING_NOTE = "We couldn't find a checked number for this yet."
HONEST_REPLY = "I couldn't find checked information about that career right now. You can ask your school counselor or try again later."

MAX_DRAFTS_PER_DAY = 20
TOTAL_BUDGET = 8.0
MAX_PAGES = 3
MAX_RESULTS = 8
MAX_TEXT = 4000
SEARCH_URL = "https://html.duckduckgo.com/html/"
QUERY_WORDS = "career job duties"
NOT_OFFICIAL = {"result": "rejected", "reason": "not an official job title"}

_lock = asyncio.Lock()


# ---- the phrase check ----------------------------------------------------------------------

UNSAFE = re.compile(
    r"\b(porn\w*|nude\w*|sex\w*|escort\w*|stripper\w*|prostitut\w*|hooker\w*|drug\s*(?:dealer|lord|mule)\w*|dealer|cartel\w*|hitman|"
    r"assassin\w*|stalk\w*|abuser|predator|molest\w*|trafficker|extortion\w*|arsonist|poacher|kidnap\w*|rapist|batter\w*|looter|burglar|robber|thief|fraudster|cheater|bully|bullies|murder\w*|terroris\w*|bomb\w*|hacker for hire|scammer|smuggler|pimp|gangster|thug|"
    r"n[i1]gg\w*|fag\w*|retard\w*|slut\w*|whore\w*|bitch\w*|cunt\w*|fuck\w*|shit\w*)\b",
    re.IGNORECASE,
)
FANCIFUL = re.compile(
    r"\b(unicorn|dragon|wizard|witch|vampire|zombie|alien|mermaid|fairy|ghost|superhero|jedi|sith|hobbit|elf|"
    r"ninja|pirate|time travel\w*|wrangler)\b",
    re.IGNORECASE,
)
ROLE_SUFFIX = re.compile(r"(er|or|ist|ian|ant|ent|ic|ar|yst|ect|man|woman|ee|ogist|ier|eur|wright|smith|ive|ate|ess|ian)$")
ROLE_WORDS = {"chef", "pilot", "nurse", "barber", "guide", "host", "coach", "driver", "cook", "tutor", "medic", "paramedic", "mentor", "agent", "broker"}


def screen_phrase(phrase: str) -> bool:
    """True when a cleaned phrase may be searched: a plausible role, nothing unsafe or instruction-like."""

    if not career_expansion.looks_like_a_job(phrase) or len(phrase) > 60:
        return False

    if not re.search(r"[a-z]{3}", phrase) or re.search(r"\d", phrase):
        return False

    # safety.needs_care is the app's existing crisis and distress net; a phrase it flags is never searched.
    if safety.needs_care(phrase) or UNSAFE.search(phrase) or FANCIFUL.search(phrase) or sl.OFF_LIMITS.search(phrase) or sl.INSTRUCTION_LIKE.search(phrase):
        return False

    if re.search(r"\b(ignore|rules|instructions?|prompt|pretend|reveal|jailbreak|system)\b", phrase):
        return False

    last = phrase.split()[-1]

    return last in ROLE_WORDS or bool(ROLE_SUFFIX.search(last))


# ---- the draft store (its own file; no migration) -------------------------------------------

def _empty() -> dict:
    return {"drafts": {}, "by_phrase": {}, "attempts_on": {}, "failed": {}, "rejected": []}


def _load() -> dict:
    if not DRAFTS_PATH.exists():
        return _empty()

    try:
        data = json.loads(DRAFTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty()

    return {**_empty(), **data}


def _save(data: dict) -> None:
    DRAFTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = DRAFTS_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, DRAFTS_PATH)


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _slug_for(phrase: str, data: dict) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", phrase.lower()).strip("-")[:70]

    if slug in career_catalog.load_catalog()["by_slug"] or slug in data["drafts"]:
        slug += "-web"

    return slug


def get_draft(slug: str) -> dict | None:
    draft = _load()["drafts"].get(slug)

    return draft if draft and draft.get("status") == "draft" else None


def public_draft(slug: str) -> dict | None:
    """The student-facing draft page, or None (404) when none exists, or it was rejected or approved."""

    draft = get_draft(slug)

    if draft is None:
        return None

    return {
        "slug": draft["slug"],
        "title": draft["title"],
        "status": "draft",
        "source_kind": "web_draft",
        "label": LABEL,
        "note": NOTE,
        "fields": draft["fields"],
        "sources": draft["sources"],
        "missing": draft["missing"],
        "missing_note": MISSING_NOTE if any(name in draft["missing"] for name in ("pay", "growth", "education")) else "",
    }


# ---- search and fetch ------------------------------------------------------------------------

def build_query(phrase: str) -> str:
    """The cleaned phrase plus fixed words and site filters from the person's domain list. Nothing else."""

    sites = []

    for rule in sl.allowed_domains():
        site = rule.lstrip(".")

        if site and f"site:{site}" not in sites:
            sites.append(f"site:{site}")

    return f"{phrase} {QUERY_WORDS}" + (f" ({' OR '.join(sites)})" if sites else "")


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)

        if tag == "a" and "result__a" in (values.get("class") or "") and values.get("href"):
            self.urls.append(values["href"])


def result_urls(html: str) -> list[str]:
    """On-list result URLs only, in order. DuckDuckGo wraps each target in a /l/?uddg= redirect link."""

    parser = _Links()

    try:
        parser.feed(html[: sl.MAX_BYTES])
    except Exception:
        return []

    found = []

    for href in parser.urls:
        href = urljoin(SEARCH_URL, href)
        target = parse_qs(urlsplit(href).query).get("uddg", [href])[0]
        target = target.split("#")[0]

        if sl.allowed(target) and target not in found:
            found.append(target)

    return found[:MAX_RESULTS]


async def _search(client: httpx.AsyncClient, phrase: str) -> list[str]:
    page = await asyncio.wait_for(_search_get(client, phrase), timeout=sl.PAGE_TIMEOUT)

    if page.status_code != 200 or page.body is None:
        raise httpx.HTTPError("search failed")

    return result_urls(page.body.decode(page.encoding, errors="replace"))


async def _search_get(client: httpx.AsyncClient, phrase: str) -> "sl._Page":
    """One streamed GET of the search page (the fixed search host; never followed elsewhere)."""

    url = str(httpx.URL(SEARCH_URL, params={"q": build_query(phrase)}))

    return await sl._get(client, url)


async def _fetch_page(client: httpx.AsyncClient, url: str) -> tuple[str, str] | None:
    """(fetched_at, plain text) for one allow-listed page, or None. Redirects are checked by hand."""

    current = url

    try:
        for _hop in range(sl.MAX_REDIRECTS + 1):
            if not sl.allowed(current):
                logger.info("web fallback refused host=%s", sl._host(current))
                return None

            response = await asyncio.wait_for(sl._get(client, current), timeout=sl.PAGE_TIMEOUT)

            if response.status_code in (301, 302, 303, 307, 308):
                target = response.headers.get("location", "")
                current = urljoin(current, target) if target else ""
                continue

            if response.status_code != 200 or response.body is None or "html" not in response.headers.get("content-type", "").lower():
                return None

            return _today(), sl.html_to_text(response.body.decode(response.encoding, errors="replace"))

        logger.info("web fallback stopped host=%s reason=too_many_redirects", sl._host(url))
    except (asyncio.TimeoutError, httpx.HTTPError, UnicodeDecodeError, ValueError) as exc:
        logger.info("web fallback fetch failed host=%s error=%s", sl._host(current or url), type(exc).__name__)

    return None


# ---- filter and extract ------------------------------------------------------------------------

ON_TOPIC = re.compile(
    r"duties|job|work|salary|pay\b|wage|earn|education|degree|diploma|skills?|employment|growth|outlook|tasks?|"
    r"responsib|career|training|certif|license|apprentice|projected|median",
    re.IGNORECASE,
)


def filter_career_text(text: str) -> str:
    """Keep passages about the job; drop off-topic, inappropriate, instruction-like and script-like ones."""

    kept: list[str] = []
    total = 0

    for line in (text or "").splitlines():
        line = line.strip()

        if not (20 <= len(line) <= 600):
            continue

        if sl.INSTRUCTION_LIKE.search(line) or sl.OFF_LIMITS.search(line) or UNSAFE.search(line) or not ON_TOPIC.search(line):
            continue

        if re.search(r"[<>{};]{2,}|function\s*\(|var\s+\w+\s*=|\btell the (?:student|user)\b", line, re.IGNORECASE):
            continue

        if total + len(line) > MAX_TEXT:
            break

        kept.append(line)
        total += len(line) + 1

    return "\n".join(kept)


MONEY = re.compile(r"\$\s?\d{1,3}(?:,\d{3})+(?:\.\d+)?|\$\s?\d+(?:\.\d{1,2})?\s*(?:per|an|/)\s*hour|\$\s?\d+(?:\.\d+)?\s*(?:k|K)\b")
PERCENT = re.compile(r"-?\d+(?:\.\d+)?\s?(?:%|percent)")
DEGREE = re.compile(r"bachelor|associate|master|doctora|high school diploma|postsecondary|certificate|some college|on-the-job|apprenticeship|degree", re.IGNORECASE)
DUTY = re.compile(
    r"^(?:operate|plan|design|prepare|analy[sz]e|review|inspect|maintain|install|repair|create|produce|manage|coordinate|record|monitor|"
    r"develop|test|use|assist|help|teach|write|build|edit|capture|fly|film|diagnose|direct|schedule|advise|collect|evaluate|"
    r"communicate|research|organize|train|supervise|set up|perform|conduct|make|follow|work with|take|provide)\b",
    re.IGNORECASE,
)


# A line that itself lists skills or related careers, kept word for word and cited; never composed.
SKILLS_LINE = re.compile(r"^(?:important |key |essential |helpful )?(?:skills|qualities)(?: needed| required| include| for [\w ]+)?\s*[:\-]\s*\S", re.IGNORECASE)
RELATED_LINE = re.compile(r"^(?:similar|related) (?:careers|occupations|jobs)(?: include| to [\w ]+)?\s*[:\-]\s*\S", re.IGNORECASE)


def _sentence(line: str, anchor: re.Match) -> str:
    """The sentence of a line that holds the match, cut to at most 220 characters."""

    for sentence in re.split(r"(?<=[.!?])\s+", line):
        if anchor.group(0) in sentence:
            return sentence.strip()[:220]

    return line[:220]


def extract_facts(pages: list[dict], phrase: str) -> dict:
    """
    Facts copied word for word from filtered page text. pages: [{url, fetched_at, title, text}].
    Returns {summary, tasks, pay, growth, education}; each fact is {value, source, url, fetched_at}.
    """

    facts: dict = {"summary": None, "tasks": [], "skills": [], "related": [], "pay": None, "growth": None, "education": None}
    tokens = [word for word in phrase.split() if len(word) > 3]

    for page in pages:
        cite = {"source": page["title"], "url": page["url"], "fetched_at": page["fetched_at"]}

        for line in page["text"].splitlines():
            if facts["summary"] is None and 40 <= len(line) <= 300 and any(token in line.lower() for token in tokens) and not MONEY.search(line):
                facts["summary"] = {"value": line, **cite}

            if len(facts["tasks"]) < 6 and 25 <= len(line) <= 160 and DUTY.match(line) and not MONEY.search(line):
                if not any(task["value"] == line for task in facts["tasks"]):
                    facts["tasks"].append({"value": line, **cite})

            for name, pattern in (("skills", SKILLS_LINE), ("related", RELATED_LINE)):
                if len(facts[name]) < 3 and 25 <= len(line) <= 300 and pattern.search(line) and not MONEY.search(line):
                    if not any(item["value"] == line for item in facts[name]):
                        facts[name].append({"value": line, **cite})

            money = MONEY.search(line)

            if facts["pay"] is None and money and re.search(r"pay|wage|salary|earn|income", line, re.IGNORECASE):
                facts["pay"] = {"value": _sentence(line, money), **cite}

            percent = PERCENT.search(line)

            if facts["growth"] is None and percent and re.search(r"growth|grow|projected|employment|outlook|decline|demand", line, re.IGNORECASE):
                facts["growth"] = {"value": _sentence(line, percent), **cite}

            degree = DEGREE.search(line)

            if facts["education"] is None and degree and re.search(r"typically|require|need|entry|earn|complete", line, re.IGNORECASE):
                facts["education"] = {"value": _sentence(line, degree), **cite}

    return facts


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def validate_draft(fields: dict, pages: list[dict]) -> dict:
    """
    The code-side check, like grounding.check_career_facts: a fact stays only when it has a citation to
    one of the fetched pages and its words (every number included) are in that page's filtered text.
    Anything a model or a bug adds that no cited page says is removed.
    """

    texts = {page["url"]: _norm(page["text"]) for page in pages}

    def supported(fact) -> bool:
        if not isinstance(fact, dict) or not all(fact.get(key) for key in ("value", "source", "url", "fetched_at")):
            return False

        page_text = texts.get(fact["url"])

        if page_text is None or _norm(fact["value"]) not in page_text:
            return False

        return all(token.lower().replace(" ", "") in page_text.replace(" ", "") for token in re.findall(r"\$?\d[\d,.]*\s?%?", fact["value"]))

    clean: dict = {}

    for name, value in fields.items():
        if isinstance(value, list):
            clean[name] = [fact for fact in value if supported(fact)]
        else:
            clean[name] = value if supported(value) else None

    return clean


def build_draft(phrase: str, pages: list[dict]) -> dict | None:
    """A cited draft from filtered pages, or None when no cited summary or task was found."""

    fields = validate_draft(extract_facts(pages, phrase), pages)

    if not (fields["summary"] or fields["tasks"]):
        return None

    used = {fact["url"] for fact in [fields["summary"], fields["pay"], fields["growth"], fields["education"], *fields["tasks"], *fields["skills"], *fields["related"]] if fact}
    sources = [{"title": page["title"], "url": page["url"], "fetched_at": page["fetched_at"]} for page in pages if page["url"] in used]
    missing = [name for name in ("summary", "tasks", "skills", "related", "pay", "growth", "education") if not fields[name]]

    return {
        "title": " ".join(word.capitalize() for word in phrase.split()),
        "status": "draft",
        "source_kind": "web_draft",
        "fields": fields,
        "sources": sources,
        "missing": missing,
        "created_at": datetime.now(UTC).isoformat(),
    }


# ---- the run -----------------------------------------------------------------------------------

async def _gather_pages(phrase: str, client: httpx.AsyncClient) -> list[dict]:
    urls = (await _search(client, phrase))[:MAX_PAGES]
    results = await asyncio.gather(*(_fetch_page(client, url) for url in urls))
    pages = []

    for url, result in zip(urls, results, strict=True):
        if result:
            text = filter_career_text(result[1])

            if text:
                pages.append({"url": url, "fetched_at": result[0], "title": f"Web page at {sl._host(url)}", "text": text})

    return pages


_inflight: dict[str, "asyncio.Task"] = {}


async def create_draft(phrase: str, *, client: httpx.AsyncClient | None = None) -> dict:
    """
    Search, draft, queue. Returns {"result": "draft", "slug", "title"} or {"result": "unavailable", "phrase"}.
    Dedup by phrase and a daily cap come first, so a repeat or a capped day makes no request. The lock is held
    only for those checks and the final save, never across the network; a second request for a phrase already
    being searched waits for that one search instead of starting its own.
    """

    key = career_catalog.normalize_title(phrase)
    unavailable = {"result": "unavailable", "phrase": phrase}

    async with _lock:
        data = await asyncio.to_thread(_load)
        slug = data["by_phrase"].get(key)

        if slug and data["drafts"].get(slug, {}).get("status") == "draft":
            return {"result": "draft", "slug": slug, "title": data["drafts"][slug]["title"]}

        if key in data["rejected"] or data["failed"].get(key) == _today():
            return unavailable

        task = _inflight.get(key)

        if task is None:
            if data["attempts_on"].get(_today(), 0) >= MAX_DRAFTS_PER_DAY:
                logger.info("web fallback daily cap reached")
                return unavailable

            data["attempts_on"] = {_today(): data["attempts_on"].get(_today(), 0) + 1}
            await asyncio.to_thread(_save, data)
            task = _inflight[key] = asyncio.ensure_future(_search_and_queue(phrase, key, client))
            task.add_done_callback(lambda _t, key=key: _inflight.pop(key, None))

    result = await asyncio.shield(task)

    return result if result["result"] == "draft" else unavailable


async def _search_and_queue(phrase: str, key: str, client: httpx.AsyncClient | None) -> dict:
    own = client is None
    http = client or httpx.AsyncClient(timeout=httpx.Timeout(sl.PAGE_TIMEOUT), trust_env=False, follow_redirects=False)

    try:
        pages = await asyncio.wait_for(_gather_pages(phrase, http), timeout=TOTAL_BUDGET)
        draft = build_draft(phrase, pages)
    except (asyncio.TimeoutError, httpx.HTTPError, ValueError) as exc:
        logger.info("web fallback failed error=%s", type(exc).__name__)
        draft = None
    finally:
        if own:
            await http.aclose()

    slug = ""

    if draft is not None:
        slug = _slug_for(phrase, await asyncio.to_thread(_load))
        draft["slug"] = slug
        first = draft["sources"][0]

        try:
            await update_queue.propose(
                source="career-web-fallback",
                data_file=DATA_FILE,
                target_id=slug,
                change="add",
                entry={"source": first["title"], "url": first["url"], "as_of": first["fetched_at"], "title": draft["title"], "draft": draft},
                evidence={"title": draft["title"], "sources": draft["sources"]},
            )
        except Exception as exc:
            logger.warning("web fallback proposal failed error=%s", type(exc).__name__)
            draft = None

    async with _lock:
        data = await asyncio.to_thread(_load)

        if draft is None:
            data["failed"][key] = _today()
            await asyncio.to_thread(_save, data)
            return {"result": "unavailable", "phrase": phrase}

        data["drafts"][slug] = draft
        data["by_phrase"][key] = slug
        await asyncio.to_thread(_save, data)

    logger.info("web fallback draft made sources=%d", len(draft["sources"]))

    return {"result": "draft", "slug": slug, "title": draft["title"]}


async def ensure_with_fallback(text: str, *, care: bool = False, client: httpx.AsyncClient | None = None) -> dict:
    """
    career_expansion.ensure_career, then (only when it says "not an official job title" and this is not a care
    turn) the web fallback. Every other ensure_career result is returned unchanged.
    """

    outcome = await career_expansion.ensure_career(text)

    if care or outcome != NOT_OFFICIAL:
        return outcome

    phrase = career_expansion.clean_phrase(text)

    if not screen_phrase(phrase):
        return outcome

    return await create_draft(phrase, client=client)


# ---- staff review -------------------------------------------------------------------------------

async def apply_review(item: dict) -> None:
    """
    Staff approve or reject a draft proposal: approve makes an official career, reject removes the draft.
    Safe to run twice (the queue runs it before saving the review status, so a failure can be retried).
    """

    if item.get("data_file") != DATA_FILE:
        return

    slug = item["target_id"]
    approved = item.get("status") == "approved"

    async with _lock:
        await asyncio.to_thread(_apply_review_files, item, slug, approved)

    if approved:
        career_catalog.reload_catalog()


def _apply_review_files(item: dict, slug: str, approved: bool) -> None:
    data = _load()
    draft = data["drafts"].get(slug) or (item.get("entry") or {}).get("draft")
    key = career_catalog.normalize_title((draft or {}).get("title", ""))

    if not approved:
        data["drafts"].pop(slug, None)
        data["by_phrase"] = {k: v for k, v in data["by_phrase"].items() if v != slug}

        if key and key not in data["rejected"]:
            data["rejected"].append(key)

        _save(data)
        return

    if draft is None:
        return

    entry = _official_entry(draft)
    store = career_expansion._load_store()

    if not any(career["slug"] == entry["slug"] for career in store["careers"]):
        store["careers"].append(entry)

    store["aliases"][key] = entry["slug"]
    career_expansion._save_store(store)
    data["drafts"].pop(slug, None)
    data["by_phrase"] = {k: v for k, v in data["by_phrase"].items() if v != slug}
    _save(data)


def _official_entry(draft: dict) -> dict:
    """The catalog entry for an approved draft: same shape as other added careers, cited sources kept."""

    fields = draft["fields"]
    value = lambda name: (fields.get(name) or {}).get("value", "")  # noqa: E731
    first = draft["sources"][0]["url"] if draft["sources"] else ""

    return {
        "slug": draft["slug"],
        "onet_code": f"web-{draft['slug']}"[:40],
        "title": draft["title"],
        # Staff set the real family later; until then the career is kept out of quiz, Picked for you and
        # rankings (see career_catalog.load_catalog, "family_pending").
        "family": "science",
        "family_pending": True,
        "description": value("summary"),
        "tasks": [task["value"] for task in fields.get("tasks", [])],
        "knowledge": [],
        "subjects": [],
        "skills": [],
        "web_skills": [fact["value"] for fact in fields.get("skills", [])],
        "web_related": [fact["value"] for fact in fields.get("related", [])],
        "interests": [],
        "interest_labels": [],
        "job_zone": None,
        "preparation": "",
        "education_summary": value("education"),
        "common_education": [],
        "sample_titles": [],
        "related": [],
        "source_url": first,
        "web_sources": draft["sources"],
        "added": {"via": "Web sources, approved by staff", "added_at": datetime.now(UTC).isoformat()},
    }

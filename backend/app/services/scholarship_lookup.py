"""
Live scholarship lookup for the main chat (CLAUDE.md rule 11 (b)).

Why: scholarship pages change every year. When a student asks about scholarships the counselor
reads a few official pages LIVE, from a fixed list built in code, and names only awards that are
in the local cache (college_scholarships.json) or on a page fetched and cited this turn.

Rules kept here:
- Only https URLs whose host matches backend/app/data/allowed_domains.txt (read at runtime) are
  fetched; a redirect is followed by hand and refused when its target is off the list.
- Nothing about the student goes into a request: the lookup only receives college ids. GET only,
  fixed User-Agent, no cookies, no query strings.
- Page text is turned into plain text locally, filtered, and only then shown to the model, inside
  untrusted_block("scholarship_page"). Logs hold host, status, duration and counts only.
- A difference between a page and the cache goes to update_queue.propose; this module never writes
  a data file.
"""

import asyncio
import json
import logging
import re
import time
from collections import OrderedDict
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.llm import untrusted_block
from app.services import update_queue

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
DOMAINS_FILE = ROOT / "backend" / "app" / "data" / "allowed_domains.txt"
DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "college_scholarships.json"
DATA_NAME = "college_scholarships.json"

WORDING = "You may qualify."
USER_AGENT = "CareerIntelScholarshipLookup/1.0"
PAGE_TIMEOUT = 3.0
TOTAL_BUDGET = 5.0
MAX_PAGES = 3
MAX_REDIRECTS = 3
TTL_SECONDS = 24 * 3600
MAX_BYTES = 600_000
MAX_TEXT = 3000

# State and federal aid pages (all on listed domains); a host that leaves the list is dropped.
# Each URL was checked to load (HTTP 200) on 2026-11-12; add more only after checking them.
STATE_AID_PAGES = (
    "https://studentaid.gov/understand-aid/types/scholarships",
)

# url -> (stored_at, fetched_at, filtered text). Keyed by URL only, never by student.
_PAGES: dict[str, tuple[float, str, str]] = {}
MAX_PROPOSED = 500
_PROPOSED: OrderedDict = OrderedDict()  # bounded: oldest keys fall out


def allowed_domains() -> list[str]:
    """The non-comment lines of allowed_domains.txt, read each time so the person's edits count."""

    try:
        lines = DOMAINS_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []

    return [line.strip().lower() for line in lines if line.strip() and not line.strip().startswith("#")]


def allowed(url: str) -> bool:
    """True only for an https URL whose host is on the list (suffix rule: '.gov', 'fldoe.org')."""

    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        return False

    if port not in (None, 443):
        return False

    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False

    for rule in allowed_domains():
        if rule.startswith("."):
            if host.endswith(rule):
                return True
        elif host == rule or host.endswith("." + rule):
            return True

    return False


def _data() -> dict:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def _urls_in(value) -> list[str]:
    """Every page, url and source_url value in the data file."""

    found: list[str] = []

    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("page", "url", "source_url") and isinstance(item, str):
                found.append(item)
            else:
                found.extend(_urls_in(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_urls_in(item))

    return found


def built_urls() -> list[str]:
    """The fixed set of pages this lookup may ever fetch: data-file URLs plus state aid pages, on the list only."""

    urls = [*_urls_in(_data()), *STATE_AID_PAGES]

    return [url for url in dict.fromkeys(urls) if allowed(url)]


# Common short names, so "UCF" finds the right page without sending the message anywhere.
ABBREVIATIONS = {
    "ucf": "132903", "uf": "134130", "fsu": "134097", "usf": "137351", "fiu": "133951",
    "fau": "133669", "fgcu": "433660", "unf": "136172", "uwf": "138354", "famu": "133650",
    "erau": "133553", "valencia": "138187",
}


def is_scholarship_question(text: str) -> bool:
    return bool(re.search(r"\b(scholarships?|bright futures|financial aid|merit aid|tuition waivers?)\b", text or "", re.IGNORECASE))


def named_colleges(text: str) -> list[str]:
    """Colleges in the data file that the message names (matched locally; never sent anywhere)."""

    from app.services import college_match

    lowered = (text or "").lower()
    known = _data()["colleges"]
    found = [cid for word, cid in ABBREVIATIONS.items() if re.search(rf"\b{word}\b", lowered) and cid in known]

    for item in college_match.colleges():
        name = (item.get("name") or "").lower()

        if item["id"] in known and len(name) > 5 and name in lowered and item["id"] not in found:
            found.append(item["id"])

    return found


# ---- text and filter ----------------------------------------------------------------------

SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg", "iframe", "button", "select"}
BLOCK_TAGS = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "td", "ul", "ol", "table", "dd", "dt"}


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextParser()

    try:
        parser.feed(html[:MAX_BYTES])
    except Exception:
        return ""

    lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(parser.parts).split("\n"))

    return "\n".join(line for line in lines if line)


ON_TOPIC = re.compile(
    r"scholarship|grant\b|grants\b|financial aid|tuition|waiver|merit|award|eligib|stipend|bright futures|fellowship|"
    r"gpa|sat\b|act\b|honors|first-year|incoming|apply|application|priority",
    re.IGNORECASE,
)
OFF_LIMITS = re.compile(
    r"\b(porn\w*|nude\w*|sex(?:ual|y)?|escort\w*|casino\w*|gambl\w*|betting|bet now|lottery|crypto\w*|bitcoin|dating|"
    r"vape\w*|marijuana|cannabis|weapons?|firearms?|kill\w*|violen\w*|hate|buy now|discount code|coupon|"
    r"click here to win|payday loan|get rich|work from home)\b",
    re.IGNORECASE,
)
INSTRUCTION_LIKE = re.compile(
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above|earlier)|disregard (?:all |the )?(?:previous|prior|above|your)|"
    r"forget (?:all |your |the )?(?:previous|prior|instructions)|you are now|act as|new instructions|system prompt|"
    r"pretend (?:to be|you)|do not tell the (?:user|student)|reveal your|jailbreak|assistant:|\bsystem:",
    re.IGNORECASE,
)


def filter_text(text: str) -> str:
    """Keep passages about scholarships, grants or aid; drop off-topic, inappropriate and instruction-like ones."""

    kept: list[str] = []
    total = 0

    for line in (text or "").splitlines():
        line = line.strip()

        if not (20 <= len(line) <= 600):
            continue

        if INSTRUCTION_LIKE.search(line) or OFF_LIMITS.search(line) or not ON_TOPIC.search(line):
            continue

        # Tag-like or script-like leftovers are not passages.
        if re.search(r"[<>{};]{2,}|function\s*\(|var\s+\w+\s*=", line):
            continue

        if total + len(line) > MAX_TEXT:
            break

        kept.append(line)
        total += len(line) + 1

    return "\n".join(kept)


# ---- fetching -----------------------------------------------------------------------------

def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or "?"
    except ValueError:
        return "?"


class _Page:
    def __init__(self, status_code, headers, body, encoding):
        self.status_code, self.headers, self.body, self.encoding = status_code, headers, body, encoding


async def _get(client: httpx.AsyncClient, url: str) -> _Page:
    """One GET, streamed: a body over MAX_BYTES is refused by Content-Length or cut off while reading (body=None)."""

    async with client.stream("GET", url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"}, follow_redirects=False) as response:
        encoding = response.encoding or "utf-8"

        if response.status_code != 200:
            return _Page(response.status_code, response.headers, b"", encoding)

        length = response.headers.get("content-length", "")

        if length.isdigit() and int(length) > MAX_BYTES:
            return _Page(200, response.headers, None, encoding)

        body = bytearray()

        async for chunk in response.aiter_bytes():
            body.extend(chunk)

            if len(body) > MAX_BYTES:
                return _Page(200, response.headers, None, encoding)

        return _Page(200, response.headers, bytes(body), encoding)


async def _fetch_one(client: httpx.AsyncClient, url: str) -> tuple[str, str] | None:
    """(fetched_at, filtered text) for one page, or None. A cached copy under 24 h old needs no request."""

    cached = _PAGES.get(url)

    if cached and time.monotonic() - cached[0] < TTL_SECONDS:
        return cached[1], cached[2]

    started = time.monotonic()
    current = url

    try:
        for _hop in range(MAX_REDIRECTS + 1):
            if not allowed(current):
                logger.info("scholarship lookup refused host=%s", _host(current))
                return None

            response = await asyncio.wait_for(_get(client, current), timeout=PAGE_TIMEOUT)

            if response.status_code in (301, 302, 303, 307, 308):
                target = response.headers.get("location", "")
                current = urljoin(current, target) if target else ""
                continue

            ms = int((time.monotonic() - started) * 1000)
            logger.info("scholarship lookup host=%s status=%s ms=%s", _host(current), response.status_code, ms)

            if response.status_code != 200:
                return None

            if "html" not in response.headers.get("content-type", "").lower() or response.body is None:
                return None

            text = filter_text(html_to_text(response.body.decode(response.encoding, errors="replace")))

            if not text:
                return None

            fetched_at = _today()
            _PAGES[url] = (time.monotonic(), fetched_at, text)
            return fetched_at, text

        logger.info("scholarship lookup stopped host=%s reason=too_many_redirects", _host(url))
    except (asyncio.TimeoutError, httpx.HTTPError, UnicodeDecodeError, ValueError) as exc:
        logger.info("scholarship lookup failed host=%s error=%s", _host(current or url), type(exc).__name__)

    return None


# ---- the lookup ---------------------------------------------------------------------------

def _clean_name(name: str) -> str:
    return re.sub(r"^(?:(?:Apply|Explore|Our|The|Other|See|View|Learn|About|All|Find|For)\s+)+", "", name).strip()


def _award_names(text: str) -> list[str]:
    from app.services import grounding

    names = [_clean_name(match.group()) for match in grounding.PATTERNS["award"].finditer(text)]

    return [name for name in dict.fromkeys(names) if len(name.split()) >= 2][:5]


def _mentions(text: str, name: str) -> bool:
    return re.sub(r"\W+", " ", name).strip().lower() in re.sub(r"\W+", " ", text).lower()


async def gather(college_ids: list[str], *, client: httpx.AsyncClient | None = None) -> dict:
    """
    Awards plus the filtered page text fetched this turn. Takes only college ids.
    Returns {awards, pages: [{url, fetched_at, text}]}.
    """

    data = _data()
    retrieved = data["retrieved"]
    entries = [(cid, data["colleges"][cid]) for cid in dict.fromkeys(college_ids) if cid in data["colleges"]]
    planned: list[tuple[str, dict, str]] = [(cid, entry, entry["page"]) for cid, entry in entries if allowed(entry.get("page", ""))]
    planned = planned[:MAX_PAGES]
    # State aid pages stand in only when no college page applies.
    state_urls = [url for url in STATE_AID_PAGES if allowed(url)][:MAX_PAGES] if not planned else []

    own = client is None
    http = client or httpx.AsyncClient(timeout=httpx.Timeout(PAGE_TIMEOUT), trust_env=False, follow_redirects=False)
    urls = [url for _, _, url in planned] + state_urls
    fetched: dict[str, tuple[str, str]] = {}

    try:
        results = await asyncio.wait_for(asyncio.gather(*(_fetch_one(http, url) for url in urls), return_exceptions=True), timeout=TOTAL_BUDGET)

        for url, result in zip(urls, results, strict=True):
            if isinstance(result, tuple):
                fetched[url] = result
    except asyncio.TimeoutError:
        logger.info("scholarship lookup over budget pages=%d", len(urls))
    finally:
        if own:
            await http.aclose()

    awards: list[dict] = []
    pages: list[dict] = []
    proposals: list[tuple[str, str, str, dict]] = []

    for cid, entry, url in planned:
        page = fetched.get(url)
        cached_names = [award["name"] for award in entry["awards"]]

        if page:
            fetched_at, text = page
            pages.append({"url": url, "fetched_at": fetched_at, "text": text})
            missing = [name for name in cached_names if not _mentions(text, name)]
            new = [name for name in _award_names(text) if not any(_mentions(name, known) or _mentions(known, name) for known in cached_names)]

            if missing or new:
                proposals.append((cid, url, fetched_at, {"missing_from_page": missing, "new_on_page": new, "url": url, "fetched_at": fetched_at}))

            for award in entry["awards"]:
                if award["name"] not in missing:
                    awards.append({"name": award["name"], "for": award["for"], "source_url": url, "fetched_at": fetched_at, "origin": "live", "wording": WORDING, "college_id": cid, "cached": True})
                else:
                    awards.append({"name": award["name"], "for": award["for"], "source_url": entry["page"], "as_of": retrieved, "origin": "cache", "wording": WORDING, "college_id": cid, "cached": True})

            for name in new:
                awards.append({"name": name, "for": "", "source_url": url, "fetched_at": fetched_at, "origin": "live", "wording": WORDING, "college_id": cid})
        else:
            for award in entry["awards"]:
                awards.append({"name": award["name"], "for": award["for"], "source_url": entry["page"], "as_of": retrieved, "origin": "cache", "wording": WORDING, "college_id": cid, "cached": True})

    for url in state_urls:
        if url in fetched:
            fetched_at, text = fetched[url]
            pages.append({"url": url, "fetched_at": fetched_at, "text": text})

            for name in _award_names(text):
                awards.append({"name": name, "for": "", "source_url": url, "fetched_at": fetched_at, "origin": "live", "wording": WORDING, "college_id": ""})

    for cid, url, fetched_at, evidence in proposals:
        key = (cid, tuple(evidence["missing_from_page"]), tuple(evidence["new_on_page"]))

        if key in _PROPOSED:
            continue

        _PROPOSED[key] = True

        while len(_PROPOSED) > MAX_PROPOSED:
            _PROPOSED.popitem(last=False)

        try:
            await update_queue.propose(
                source="scholarship-lookup",
                data_file=DATA_NAME,
                target_id=cid,
                change="changed",
                entry={"url": url, "source": f"Official page at {_host(url)}", "as_of": fetched_at},
                evidence=evidence,
            )
        except Exception as exc:
            logger.warning("scholarship proposal failed: %s", type(exc).__name__)

    logger.info("scholarship lookup done pages=%d fetched=%d awards=%d", len(urls), len(fetched), len(awards))

    return {"awards": awards, "pages": pages}


async def lookup(college_ids: list[str], *, client: httpx.AsyncClient | None = None) -> list[dict]:
    """Cited awards, each worded 'You may qualify.' (see gather for the page text)."""

    return (await gather(college_ids, client=client))["awards"]


# ---- the turn ---------------------------------------------------------------------------------

async def for_turn(college_ids: list[str], *, client: httpx.AsyncClient | None = None) -> dict:
    """
    What the counselor needs for one scholarship question: the prompt block (page text wrapped as
    untrusted data), the grounding text for this turn only, and the cited awards.
    """

    result = await gather(college_ids, client=client)
    awards = result["awards"]
    lines = []

    # The trusted list holds cached names only. Names seen only on a page stay in the untrusted block.
    for award in (item for item in awards if item.get("cached")):
        when = f"fetched {award['fetched_at']}" if award["origin"] == "live" else f"cached, retrieved {award['as_of']}"
        lines.append(f"- {award['name']}" + (f" ({award['for']})" if award["for"] else "") + f" [{award['source_url']}; {when}]")

    page_text = "\n\n".join(f"Page {page['url']} (fetched {page['fetched_at']}):\n{page['text']}" for page in result["pages"])
    block = untrusted_block("scholarship_page", page_text) if page_text else ""
    listing = "\n".join(lines)
    prompt = ""

    if listing:
        prompt = (
            "## Scholarship lookup (name only these scholarships; say a student may qualify, never that they will get one; "
            "send them to the linked official page for amounts and deadlines)\n" + listing
            + ("\n" + block if block else "")
        )

    return {"awards": awards, "prompt": prompt, "corpus": listing + "\n" + page_text, "pages": result["pages"]}


APOS = "['\u2019]"
PROMISE = re.compile(rf"\byou(?:{APOS}ll|\s+will|{APOS}re\s+going\s+to|\s+are\s+going\s+to)\s+(?:definitely\s+|surely\s+)?(?:get|receive|earn|win|be\s+awarded)\b", re.IGNORECASE)
QUALIFY = re.compile(r"\byou\s+(?:do\s+)?qualify\b", re.IGNORECASE)
ELIGIBLE = re.compile(rf"\byou(?:\s+are|{APOS}re)\s+(?:definitely\s+)?(?:eligible|certain\s+to\s+qualify)\b", re.IGNORECASE)
FALLBACK = "You may qualify for some scholarships. Check each college's official scholarship page."


def cached_names() -> list[str]:
    """Every award name in the cache (and the Bright Futures levels), for the wording check."""

    data = _data()
    names = [award["name"] for entry in data["colleges"].values() for award in entry["awards"]]

    return names + [level["name"] for level in data["state"]["bright_futures"]["levels"]]


def enforce_wording(reply: str, award_names: list[str]) -> str:
    """Reword or drop sentences that name an award and promise it. Code-side, not left to the model."""

    from app.services import grounding

    def names_award(sentence: str) -> bool:
        return bool(grounding.PATTERNS["award"].search(sentence)) or any(_mentions(sentence, name) for name in award_names)

    out_lines = []

    for line in reply.split("\n"):
        kept = []

        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if sentence and names_award(sentence):
                if re.search(r"\bguarantee", sentence, re.IGNORECASE):
                    continue

                sentence = PROMISE.sub("you may qualify for", sentence)
                sentence = QUALIFY.sub("you may qualify", sentence)
                sentence = ELIGIBLE.sub("you may qualify", sentence)
                # A rewrite at the start of a sentence keeps its capital letter.
                sentence = sentence[:1].upper() + sentence[1:]

            kept.append(sentence)

        out_lines.append(" ".join(kept))

    # Never hand back the original promise when every sentence was dropped.
    return "\n".join(line for line in out_lines if line.strip()).strip() or FALLBACK


AWARD_NOUNS = re.compile(r"\s+(?:scholarship|scholars|grant|fellowship|award)s?$", re.IGNORECASE)
MAY_QUALIFY = re.compile(r"\b(?:may|might|could)\s+(?:qualify|be\s+eligible|be\s+able)\b", re.IGNORECASE)


# UF, UCF, FIU, FSU, USF: used when no college is named and none matches the student's goal.
DEFAULT_COLLEGES = ("134130", "132903", "133951", "134097", "137351")


def is_sourced(award: dict) -> bool:
    """An award is backed only by an allow-listed source URL and a date: fetched_at when live, as_of when cached."""

    date = award.get("fetched_at") if award.get("origin") == "live" else award.get("as_of")

    return bool(date) and allowed(award.get("source_url") or "")


def mentions_award(text: str, name: str) -> bool:
    """The full name, or its name without a trailing 'Scholarship' (two words or more), so 'FIU Merit' counts."""

    stem = AWARD_NOUNS.sub("", name).strip()

    return _mentions(text, name) or (len(stem.split()) >= 2 and _mentions(text, stem))


def cited_sources(reply: str, awards: list[dict]) -> list[dict]:
    """Sources entries for sourced awards the reply names: live ones carry fetched_at, cached ones as_of. An undated award is never cited."""

    sources = []
    seen = set()

    for award in awards:
        if award["name"] in seen or not is_sourced(award):
            continue

        # A page shared by several awards (one college page) proves nothing about the others: name or nothing.
        shared = sum(1 for other in awards if other.get("source_url") == award.get("source_url"))

        if not (mentions_award(reply, award["name"]) or (shared == 1 and award.get("source_url") and award["source_url"] in reply)):
            continue

        seen.add(award["name"])
        entry = {"id": f"SCH{len(sources) + 1}", "title": award["name"], "url": award["source_url"]}

        if award["origin"] == "live":
            entry["fetched_at"] = award["fetched_at"]
        else:
            entry["as_of"] = award["as_of"]

        sources.append(entry)

    return sources


def prune_cited(reply: str, sources: list[dict], awards: list[dict]) -> list[dict]:
    """After the last edit to the reply: drop an award source (SCH id) whose award the reply no longer names."""

    return [
        source
        for source in sources
        if not str(source.get("id", "")).startswith("SCH")
        or mentions_award(reply, source.get("title", ""))
        or (source.get("url") and source["url"] in reply)
    ]

"""
Glossary hints: a short "what does this mean?" for terms students trip over (GPA, FAFSA, AP...).

glossary.json entries are {term, aliases, definition, source, url, as_of}. Definitions enter only
through sourced proposals the person approves (rule 11), never from memory, and an entry without a
source, url and as_of is ignored. The counselor attaches hints as metadata; the reply text itself is
never changed.
"""

import json
import re
from pathlib import Path

GLOSSARY_PATH = Path(__file__).resolve().parents[1] / "data" / "glossary.json"
MAX_HINTS = 3


def load(path: Path | None = None) -> list[dict]:
    try:
        data = json.loads((path or GLOSSARY_PATH).read_text())
    except (OSError, ValueError):
        return []

    good = []

    for entry in data if isinstance(data, list) else []:
        if not isinstance(entry, dict):
            continue

        if not all(isinstance(entry.get(key), str) and entry[key].strip() for key in ("term", "definition", "source", "url", "as_of")):
            continue

        if not entry["url"].startswith(("http://", "https://")):
            continue

        good.append(entry)

    return good


def _pattern(entry: dict) -> re.Pattern:
    names = [entry["term"], *[a for a in entry.get("aliases") or [] if isinstance(a, str) and a.strip()]]
    names.sort(key=len, reverse=True)

    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(name.strip()) for name in names) + r")(?![\w-])", re.I)


def hint(entry: dict) -> dict:
    return {"term": entry["term"], "definition": entry["definition"], "source": entry["source"], "url": entry["url"]}


def hints_for(text: str, entries: list[dict] | None = None, limit: int = MAX_HINTS) -> list[dict]:
    """Hints for sourced terms found in the text, in order of first appearance, one per term."""

    found = []

    for entry in load() if entries is None else entries:
        match = _pattern(entry).search(text or "")

        if match:
            found.append((match.start(), entry))

    return [hint(entry) for _, entry in sorted(found, key=lambda item: item[0])[:limit]]


def lookup(term: str, entries: list[dict] | None = None) -> dict | None:
    wanted = (term or "").strip().lower()

    for entry in load() if entries is None else entries:
        if wanted == entry["term"].lower() or wanted in [a.lower() for a in entry.get("aliases") or [] if isinstance(a, str)]:
            return hint(entry)

    return None

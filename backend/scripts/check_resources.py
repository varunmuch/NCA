"""
Check every curated resource link: ok, changed or broken.

Only HTTP GET/HEAD status, the final URL and a hash of the page are looked at; no content is
stored and no student data is sent. For each resource:
  ok       the page answers and matches what was seen last time. as_of and last_checked are set
           to today: they are only ever set from a real check.
  changed  it answers but the page hash or the final address differs from last time. Only
           last_checked is set, and a proposal goes to the update review queue. Nothing a
           student sees changes until a person approves it.
  broken   no answer or an error status. It is marked broken and not dated.

  python3 -m scripts.check_resources [--write] [--no-queue]   (run from backend/)
"""

import argparse
import asyncio
import hashlib
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import httpx

PATH = Path(__file__).resolve().parents[1] / "app" / "data" / "career_resources.json"
DATA_FILE = "backend/app/data/career_resources.json"
MAX_BYTES = 200_000
USER_AGENT = "career-link-checker/1.0"


def resource_entries(data: dict) -> list[dict]:
    return list(data.get("general", [])) + [item for items in (data.get("families") or {}).values() for item in items]


def _same_place(first: str, second: str) -> bool:
    a, b = urlsplit(first), urlsplit(second)

    return (a.netloc.lower().removeprefix("www."), a.path.rstrip("/")) == (b.netloc.lower().removeprefix("www."), b.path.rstrip("/"))


async def check_one(client: httpx.AsyncClient, entry: dict) -> dict:
    """Return {status, content_hash, final_url, detail} for one entry."""

    try:
        response = await client.get(entry["url"], follow_redirects=True)
    except httpx.HTTPError as exc:
        return {"status": "broken", "detail": type(exc).__name__}

    if response.status_code >= 400:
        return {"status": "broken", "detail": f"HTTP {response.status_code}"}

    digest = hashlib.sha256(response.content[:MAX_BYTES]).hexdigest()[:16]
    final = str(response.url)
    moved = not _same_place(entry["url"], final)
    changed = moved or bool(entry.get("content_hash")) and entry["content_hash"] != digest

    return {"status": "changed" if changed else "ok", "content_hash": digest, "final_url": final, "detail": "redirected" if moved else ""}


def apply_result(entry: dict, result: dict, today: str) -> None:
    """Stamp provenance only. as_of moves only on a clean check; broken is never dated."""

    entry["status"] = result["status"]

    if result["status"] == "broken":
        return

    entry["last_checked"] = today

    if result["status"] == "ok":
        entry["as_of"] = today
        entry["content_hash"] = result["content_hash"]


async def run(entries: list[dict], today: str, client: httpx.AsyncClient | None = None, concurrency: int = 8) -> list[dict]:
    own = client is None
    client = client or httpx.AsyncClient(timeout=15, headers={"User-Agent": USER_AGENT})
    gate = asyncio.Semaphore(concurrency)

    async def one(entry: dict) -> dict:
        async with gate:
            return await check_one(client, entry)

    try:
        results = await asyncio.gather(*(one(entry) for entry in entries))
    finally:
        if own:
            await client.aclose()

    for entry, result in zip(entries, results, strict=True):
        apply_result(entry, result, today)

    return [{"id": entry["id"], "url": entry["url"], **result} for entry, result in zip(entries, results, strict=True)]


async def queue(report: list[dict], today: str) -> int:
    from app.services import update_queue

    count = 0

    for item in report:
        if item["status"] == "ok":
            continue

        evidence = {"url": item["url"], "final_url": item.get("final_url", ""), "retrieved_at": today, "detail": item["detail"]}
        count += bool(await update_queue.propose("resource_checker", DATA_FILE, item["id"], item["status"], {}, evidence))

    return count


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="write status, last_checked and as_of back to the file")
    parser.add_argument("--no-queue", action="store_true", help="do not queue proposals")
    args = parser.parse_args()
    today = date.today().isoformat()
    data = json.loads(PATH.read_text(encoding="utf-8"))
    report = await run(resource_entries(data), today)
    counts = {status: sum(item["status"] == status for item in report) for status in ("ok", "changed", "broken")}
    queued = 0 if args.no_queue else await queue(report, today)

    if args.write:
        PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps({"checked": len(report), **counts, "queued": queued, "problems": [item for item in report if item["status"] != "ok"]}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
